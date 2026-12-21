"""Owner-side Hermes chat supervisor. Its configuration and methods are never MCP tools."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, fields, replace
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import stat
import subprocess
import tarfile
import tempfile
import threading
import time

from .admin_panel_client import owner_rpc, _connect
from .hermes_protocol import require_broker
from .hermes_resume import resume_config, resume_requested
from .hermes_guest import NATIVE_SESSION
from .hermes_data import ChatDataSocket, peer_identity
from .managed_session import ManagedSandbox
from .opencode_runtime import private_write
from .policy import ConnectorPolicy
from .runtime_bridge import (LOOPBACK, RUNTIME_PORT, SANDBOX_SOCKET, RuntimeBridge,
                             validate_model, validate_port)
from .sandbox import (MemoryBinding, SandboxError, _check_memory_session, _config_file,
                      _trusted_bwrap, build_command, load_policy, _audit_workspace, _reject_nested_mounts)
from .secureio import canonical_path, read_private, strict_json_loads
from .store import _scope

_PACKAGE = Path(__file__).resolve(strict=True).parent
_MODULES = frozenset('acp_adapter agent assets cron gateway hermes_agent hermes_cli hermes_platform '
                     'locales persistence plugins pm providers session_rules skills tools tui_gateway utils'.split())
_TOP = {'LICENSE', 'SOUL.md', 'pyproject.toml', 'cli-config.yaml.example'}
_PATHS = ('policy', 'admin_socket', 'data_socket', 'admin_key_file', 'database', 'runtime_dir',
          'hermes_source', 'hermes_install', 'memory_venv')
_GUEST_HOME = '/run/hermes-home'
_MEM_PY = '/opt/memory-venv/bin/python'
_HERMES_PY = '/opt/hermes-venv/bin/python'
_DEV_BOOT = "import runpy,sys;sys.path.insert(0,'/opt/memory-dev');runpy.run_module(sys.argv.pop(1),run_name='__main__')"

_TURN_IDLE_SECONDS = 480
_ARTIFACTS = '/artifacts'


def _chat_rights_ok(rights) -> bool:
    # rc8: cualquier combinación válida de derechos del conector, incluida
    # la granularidad create/update. El borrado sigue siendo exclusivo del
    # propietario (panel/CLI), nunca de un chat de Hermes.
    if not isinstance(rights, str):
        return False
    try:
        return 'delete' not in ConnectorPolicy.from_values('hermes-chat', rights).rights
    except ValueError:
        return False


class TurnIdleTimeout(TimeoutError):
    """No guest output or traffic from the permitted local model during the idle window."""


def _artifact_directory(cfg, spec, conversation):
    if not isinstance(conversation, tuple) or len(conversation) != 2:
        raise ValueError('Identidad del chat de Hermes no válida')
    profile, session_id = conversation
    if not all(isinstance(value, str) and 0 < len(value) <= 4096 for value in (profile, session_id)):
        raise ValueError('Identidad del chat de Hermes no válida')
    binding = [str(cfg.database), str(cfg.policy), cfg.space, spec.project_id, str(spec.workspace),
               spec.read_only, sorted(spec.excluded_dirs), profile, session_id]
    digest = hashlib.sha256(json.dumps(binding).encode()).hexdigest()
    root = cfg.database.parent / 'hermes-artifacts'
    directory = root / digest
    for path in (root, directory):
        canonical_path(path)
        path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700 or os.path.ismount(path)):
            raise SandboxError('Directorio de archivos del chat no válido')
    return directory


class BrokerRestarted(RuntimeError):
    """The authenticated broker restarted before the model or tools began this turn."""


class GrantRevoked(PermissionError):
    """The current broker instance rejected this chat's grant; a new grant is not implicit."""


@dataclass(frozen=True)
class HermesChatSettings:
    policy: Path
    space: str
    admin_socket: Path
    data_socket: Path
    admin_key_file: Path
    database: Path
    runtime_dir: Path
    hermes_source: Path
    hermes_commit: str
    hermes_install: Path
    memory_venv: Path
    model: str
    model_port: int
    context_length: int
    rights: str = 'read'
    ttl_seconds: int = 3600
    new_projects_writable: bool = False

    @classmethod
    def from_file(cls, path):
        path = Path(path)
        _config_file(path)
        obj = strict_json_loads(read_private(path, limit=65536))
        if not isinstance(obj, dict) or set(obj) - {f.name for f in fields(cls)}:
            raise ValueError('Configuración de Hermes desconocida')
        return cls(**obj)

    def checked(self):
        paths = {}
        for name in _PATHS:
            raw = Path(getattr(self, name))
            if name == 'memory_venv' and str(raw) == '@installed':
                site_packages = _PACKAGE.parent
                if (site_packages.name != 'site-packages' or site_packages.parent.parent.name != 'lib'
                        or not (site_packages.parent.parent.parent / 'pyvenv.cfg').is_file()):
                    raise ValueError('@installed requiere el paquete instalado en un entorno virtual')
                raw = site_packages.parent.parent.parent
            if not raw.is_absolute():
                raise ValueError('Se requiere una ruta absoluta del propietario')
            paths[name] = canonical_path(raw)
        _scope(self.space, 'space')
        validate_model(self.model)
        if type(self.model_port) is not int:
            raise ValueError('Puerto del modelo no válido')
        validate_port(self.model_port)
        if (type(self.context_length) is not int or not 1 <= self.context_length <= 2**24
                or type(self.new_projects_writable) is not bool
                or not _chat_rights_ok(self.rights)
                or type(self.ttl_seconds) is not int or not 30 <= self.ttl_seconds <= 86400
                or not re.fullmatch(r'[0-9a-f]{40}(?:[0-9a-f]{24})?', self.hermes_commit)):
            raise ValueError('Parámetros de Hermes, revisión o permiso no válidos')
        info = paths['runtime_dir'].stat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError('El directorio de sesiones debe existir, ser privado y del propietario')
        return replace(self, **paths)


def _controller_paths(cfg, settings_file):
    return (cfg.admin_socket.parent, cfg.data_socket.parent, cfg.admin_key_file.parent,
            cfg.database.parent, cfg.runtime_dir, cfg.policy, *((Path(settings_file),) if settings_file else ()))


def protected_workspace_paths(cfg, settings_file=None):
    private = ('.ssh', '.gnupg', '.config', '.aws', '.kube', '.codex', '.local/share/keyrings',
               '.synapsys-memory')
    gateway_root = os.environ.get('SYNAPSYS_HERMES_GATEWAY_ROOT')
    return (*_controller_paths(cfg, settings_file), *(Path.home() / path for path in private),
            *((Path(gateway_root).resolve(),) if gateway_root else ()),
            cfg.hermes_source, cfg.hermes_install.parent.parent, cfg.memory_venv, _PACKAGE)


def _overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def _trusted(path, *, directory=False):
    path = canonical_path(path)
    info = path.stat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o022:
        raise ValueError('La instalación contiene una ruta no confiable')
    return path


def _source_archive(cfg, destination):
    # Use commit objects, never working-tree files, hooks, user configuration or untracked secrets.
    source = _trusted(cfg.hermes_source, directory=True)
    destination.mkdir(mode=0o700)
    env = {'PATH': os.defpath, 'LANG': 'C', 'HOME': '/nonexistent', 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_TERMINAL_PROMPT': '0'}
    git = ['/usr/bin/git', '-C', str(source)]
    roots = subprocess.check_output([*git, 'ls-tree', '-z', '--name-only', cfg.hermes_commit],
                                    env=env, stderr=subprocess.DEVNULL, timeout=15).decode().split('\0')
    names = [name for name in roots if name in _MODULES or name in _TOP
             or re.fullmatch(r'[a-zA-Z0-9_]+\.py', name)]
    if not {'agent', 'hermes_cli', 'cli.py', 'pyproject.toml'} <= set(names):
        raise ValueError('La revisión no contiene el runtime de Hermes')
    proc = subprocess.Popen([*git, 'archive', '--format=tar', cfg.hermes_commit, '--', *names],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    try:
        count = size = 0
        with tarfile.open(fileobj=proc.stdout, mode='r|') as archive:
            for member in archive:
                relative = Path(member.name)
                if (relative.is_absolute() or '..' in relative.parts or not relative.parts
                        or relative.parts[0] not in names):
                    raise ValueError('Archivo de la revisión no válido')
                if not member.isfile():
                    continue
                count += 1
                size += member.size
                if size > 200 * 1024**2 or count > 20000 or member.size > 24 * 1024**2:
                    raise ValueError('El runtime excede el presupuesto de extracción')
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as inp, target.open('xb') as out:
                    while chunk := inp.read(65536):
                        out.write(chunk)
                if member.mode & 0o111:
                    target.chmod(0o700)
        if proc.wait(timeout=10) != 0 or not (destination / 'hermes_cli/main.py').is_file():
            raise ValueError('No se pudo obtener la revisión de Hermes')
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def _runtime_mounts(cfg):
    install = _trusted(cfg.hermes_install, directory=True)
    if install.parent.name != 'installs':
        raise ValueError('Falta la instalación generacional de Hermes')
    facts = _trusted(install / 'facts.json')
    if facts.stat().st_size > 1024**2:
        raise ValueError('Metadatos de instalación demasiado grandes')
    generation = _trusted(Path(strict_json_loads(facts.read_bytes())['packages']['venv']['environment']),
                          directory=True)
    if (generation.parent.parent != install / 'environments' or generation.name != 'venv'):
        raise ValueError('La generación de Hermes está fuera de su instalación')
    args = []
    sources = []
    def mount(path, dest):
        sources.append(path)
        args.extend(('--ro-bind', str(path), str(dest)))
    for venv, destination in ((generation, '/opt/hermes-venv'), (cfg.memory_venv, '/opt/memory-venv')):
        _trusted(venv, directory=True)
        venv_cfg = _trusted(venv / 'pyvenv.cfg')
        python = _trusted((venv / 'bin/python').resolve(strict=True))
        if not re.fullmatch(r'python3(?:\.[0-9]+[t]?)?', python.name) or python.parent.name != 'bin':
            raise ValueError('Intérprete no admitido')
        if not python.is_relative_to('/usr'):
            base = python.parent.parent
            if (venv != generation or base.parent != install.parent.parent / 'tools'
                    or not base.name.startswith('python-')):
                raise ValueError('El intérprete debe ser de sistema o de la instalación de Hermes')
            mount(_trusted(base, directory=True), base)
        lib = _trusted(venv / 'lib', directory=True)
        if not any(lib.glob('python*/site-packages')):
            raise ValueError('Entorno Python incompleto')
        mount(lib, destination + '/lib')
        mount(venv_cfg, destination + '/pyvenv.cfg')
        args += ['--dir', destination + '/bin', '--symlink', str(python), destination + '/bin/python']
    # The guest launches MCP from its installed wheel, with its own data and dependencies.
    # An explicitly selected source checkout can use an editable development environment.
    package = _PACKAGE
    sites = list((cfg.memory_venv / 'lib').glob('python*/site-packages'))
    if len(sites) != 1:
        raise ValueError('No se pudo identificar la instalación de Memory')
    installed = sites[0] / 'synapsys_memory'
    if installed.exists():
        module_args = ['-IB', '-m']
        _trusted(installed, directory=True)
        _trusted(installed / 'mcp_server.py')
    elif package.parent.name == 'src' and (package.parent.parent / 'pyproject.toml').is_file():
        module_args = ['-IB', '-c', _DEV_BOOT]
        guest_package = Path('/opt/memory-dev/synapsys_memory')
        for path in sorted(package.rglob('*.py')):
            # Development source contains code only. A 0700 owning checkout also protects
            # a newly created group-writable file with a single link.
            relative = path.relative_to(package)
            if any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:\.py)?', part) for part in relative.parts):
                continue
            info = path.lstat()
            if (path.resolve(strict=True) != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o002
                    or (info.st_mode & 0o020 and not any(
                        parent.stat().st_uid == os.geteuid() and parent.stat().st_mode & 0o077 == 0
                        for parent in (package, *package.parents)))):
                raise ValueError('El paquete de desarrollo de Memory no es de confianza')
            mount(path, guest_package / relative)
    else:
        raise ValueError('La venv de Memory debe contener el paquete instalado')
    mount(_trusted(package / 'hermes_guest.py'), '/opt/hermes-guest.py')
    return args, tuple(sources), module_args


def _guest_config(cfg, module_args=None):
    if module_args is None:
        module_args = ['-IB', '-m']
    url = f'http://{LOOPBACK}:{RUNTIME_PORT}/v1'
    local = {'provider': 'custom', 'base_url': url, 'api_key': 'local'}
    return {'model': {**local, 'default': cfg.model, 'api_mode': 'chat_completions',
                      'context_length': cfg.context_length}, 'fallback_providers': [],
            'auxiliary': {name: {**local, 'model': cfg.model} for name in
                          ('compression', 'approval', 'review', 'title_generation', 'mcp')},
            'agent': {'system_prompt': 'Guarda el plan, los avances y los informes que deban sobrevivir '
                                       'al turno en /artifacts, la carpeta privada de esta conversación. '
                                       'Comprueba allí el trabajo anterior al retomar una tarea. /tmp es temporal. '
                                       'Respeta los permisos de /workspace.'},
            'terminal': {'backend': 'local', 'cwd': '/workspace', 'auto_source_bashrc': False},
            'memory': {'memory_enabled': False, 'user_profile_enabled': False,
                       'prefetch_spill_enabled': False, 'provider': ''},
            'mcp_servers': {'synapsys-memory': {'command': _MEM_PY,
                'args': [*module_args, 'synapsys_memory.mcp_server'],
                'env': {'SYMEM_BROKER_SOCKET': '/run/synapsys-memory/data.sock',
                        'SYMEM_SESSION_TOKEN_FILE': '/run/synapsys-memory/session.token'},
                'tools': {'resources': False, 'prompts': False}}}}


def _history_json(messages):
    if (not isinstance(messages, list) or len(messages) > 10000
            or any(not isinstance(message, dict) or message.get('role') not in ('user', 'assistant', 'tool')
                   for message in messages)):
        raise ValueError('El historial canónico contiene mensajes no válidos')
    data = json.dumps(messages, allow_nan=False, ensure_ascii=False)
    if len(data.encode()) > 4 * 1024**2:
        raise ValueError('El historial canónico excede el presupuesto')
    return data


class HermesChat:
    """One fixed owner-selected project and grant, one private Hermes history per open chat."""

    @classmethod
    def open(cls, settings, project, *, history=None, expected_workspace=None, expected_space=None, conversation=None):
        settings_file = None
        if not isinstance(settings, HermesChatSettings):
            settings_file = Path(settings)
            settings = HermesChatSettings.from_file(settings_file)
        self = cls()
        self._cfg = cfg = settings.checked()
        self._lock = threading.RLock()
        self._turn_lock = threading.Lock()
        self._process = None
        self._native_session = None
        self._has_history = bool(history)
        self._resume_bridge = None
        self._closed = False
        self._grant = None
        self._stack = ExitStack()
        try:
            self._bwrap = _trusted_bwrap()
            self._mounts, sources, self._module_args = _runtime_mounts(cfg)
            protected = _controller_paths(cfg, settings_file)
            # build_command mounts the system runtime read-only. Secrets must be outside it.
            if any(path.is_relative_to(Path(system).resolve()) for system in ('/usr', '/bin', '/lib', '/lib64', '/sbin')
                   for path in (*protected, cfg.hermes_install.parent.parent, Path.home())):
                raise ValueError('Los datos privados están dentro de una ruta de sistema compartida')
            for source in sources:
                if any(_overlaps(source, private) for private in protected):
                    raise ValueError('El runtime se solapa con datos privados del controlador')
            self._protected = protected_workspace_paths(cfg, settings_file)
            self._spec = load_policy(cfg.policy, project, protected_paths=self._protected, workspace_only=True)
            if ((expected_workspace is not None and Path(expected_workspace) != self._spec.workspace)
                    or (expected_space is not None and expected_space != cfg.space)):
                raise SandboxError('La asignación del chat ya no coincide con su registro')
            self._private = Path(self._stack.enter_context(tempfile.TemporaryDirectory(prefix='h-', dir=cfg.runtime_dir)))
            self._home = self._private / 'home'
            self._home.mkdir(mode=0o700)
            _source_archive(cfg, self._private / 'code')
            self._config = self._private / 'config.yaml'
            config = _guest_config(cfg, self._module_args)
            self._history = None
            if history is not None:
                encoded = _history_json(history)
                self._history = self._private / 'history.json'
                private_write(self._history, encoded)
                config['prefill_messages_file'] = '/run/owner-history.json'
            private_write(self._config, json.dumps(config))
            self._broker_args = (cfg.database, cfg.admin_socket, cfg.admin_key_file)
            self._instance = require_broker(*self._broker_args)
            with _connect(cfg.admin_socket, admin=True) as a, _connect(cfg.data_socket, admin=False) as b:
                broker_peer = peer_identity(a)
                if cfg.admin_socket.samefile(cfg.data_socket) or broker_peer != peer_identity(b):
                    raise ValueError('Los canales de datos y administración no corresponden al mismo broker')
            self._grant = 'hermes-' + secrets.token_hex(16)
            self._grant_deadline = time.monotonic() + cfg.ttl_seconds
            grant = owner_rpc(*self._broker_args, 'grant', session=self._grant, client='hermes-isolated', space=cfg.space,
                                     project=project, rights=cfg.rights, ttl_seconds=cfg.ttl_seconds,
                                     peer_uid=os.geteuid())
            self._token = self._private / 'session.token'
            guest_key = secrets.token_urlsafe(48)
            private_write(self._token, guest_key)
            self._data = ChatDataSocket(self._private / 'data.sock', cfg.data_socket, peer=broker_peer,
                                        grant=grant['token'], guest_key=guest_key)
            self._stack.callback(self._data.close)
            self._spec = replace(self._spec, memory=MemoryBinding(self._data.path, self._token, cfg.space))
            _check_memory_session(self._spec)
            if conversation is None:
                self._artifacts = self._private / 'artifacts'
                self._artifacts.mkdir(mode=0o700)
            else:
                self._artifacts = _artifact_directory(cfg, self._spec, conversation)
            self._bridge = RuntimeBridge(self._private / 'runtime.sock', cfg.model_port, cfg.model)
            self._stack.callback(self._bridge.close)
            self._bridge.start()
            return self
        except BaseException:
            self.close()
            raise

    def _before_turn(self):
        def check_instance():
            if require_broker(*self._broker_args) != self._instance:
                self._grant = None  # The old service owned the grant and discarded it at shutdown.
                raise BrokerRestarted('Memory ha reiniciado antes de comenzar el turno')

        check_instance()
        try:
            _check_memory_session(self._spec)
        except SandboxError as exc:
            if isinstance(exc.__cause__, PermissionError):
                check_instance()
                raise GrantRevoked('El permiso de este chat ha caducado o ha sido revocado') from None
            raise

    def _command(self, prompt_file):
        cfg = self._cfg
        spec = load_policy(cfg.policy, self._spec.project_id, protected_paths=self._protected, workspace_only=True)
        if replace(spec, memory=self._spec.memory) != self._spec:
            raise SandboxError('La definición del proyecto cambió durante el chat')
        args = [_MEM_PY, *self._module_args, 'synapsys_memory.runtime_bridge', 'client', '--',
                _HERMES_PY, '-IB', '/opt/hermes-guest.py', 'chat', '--query-file', '/run/prompt', '--oneshot',
                '--format', 'stream-json', '--toolsets', 'terminal,file,mcp-synapsys-memory',
                '--in', '/workspace', '--max-turns', '16']
        if self._native_session is not None:
            args += ['--resume', self._native_session]
        guest_spec = self._spec
        bridge = self._resume_bridge or self._bridge
        config = self._config
        artifacts = self._artifacts
        if self._resume_bridge:
            # One fresh turn only. No project files, artifacts, session token or MCP socket.
            args[args.index('--toolsets') + 1] = 'skills'
            artifacts = self._private / 'empty'
            artifacts.mkdir(mode=0o700, exist_ok=True)
            guest_spec = replace(guest_spec, memory=None, read_only=True, workspace=artifacts, excluded_dirs=())
            config = self._private / 'resume.json'
            private_write(config, json.dumps(resume_config(_guest_config(cfg, self._module_args))))
        cmd = build_command(guest_spec, args, bwrap=self._bwrap)
        pos = cmd.index('--')
        history = ['--ro-bind', str(self._history), '/run/owner-history.json'] if self._history else []
        canonical_path(self._artifacts)
        _reject_nested_mounts(self._artifacts)
        _audit_workspace(self._artifacts, ())
        cmd[pos:pos] = ['--ro-bind' if self._resume_bridge else '--bind', str(artifacts), _ARTIFACTS,
                        *history, *self._mounts,
                        '--ro-bind', str(self._private / 'code'), '/opt/hermes-source',
                        '--bind', str(self._home), _GUEST_HOME, '--ro-bind', str(config), _GUEST_HOME + '/config.yaml',
                        '--ro-bind', str(prompt_file), '/run/prompt', '--ro-bind', str(bridge.path), SANDBOX_SOCKET,
                        '--setenv', 'HERMES_HOME', _GUEST_HOME, '--setenv', 'XDG_DATA_HOME', '/tmp/data',
                        '--setenv', 'XDG_STATE_HOME', '/tmp/state', '--setenv', 'HF_HUB_OFFLINE', '1',
                        '--setenv', 'NO_COLOR', '1', '--setenv', 'GIT_CONFIG_NOSYSTEM', '1',
                        '--setenv', 'GIT_CONFIG_GLOBAL', '/dev/null']
        return cmd

    def turn(self, prompt):
        return self.turn_result(prompt)['text']

    def turn_result(self, prompt, *, history=None):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode('utf-8')) > 64000:
            raise ValueError('El mensaje debe tener entre 1 y 64000 bytes')
        with self._turn_lock:
            try:
                with self._lock:
                    if self._closed:
                        raise RuntimeError('El chat está cerrado')
                    self._before_turn()
                    if history is not None:
                        # The gateway owns the canonical transcript and can recover/rewind it.
                        # Use exactly that snapshot with a fresh native SID and the same grant.
                        encoded = _history_json(history)
                        self._history = self._private / 'history.json'
                        self._history.unlink(missing_ok=True)
                        private_write(self._history, encoded)
                        config = _guest_config(self._cfg, self._module_args)
                        config['prefill_messages_file'] = '/run/owner-history.json'
                        self._config.unlink()
                        private_write(self._config, json.dumps(config))
                        self._native_session = None
                    fresh = not history if history is not None else not self._has_history
                    if fresh and self._native_session is None and resume_requested(prompt):
                        self._resume_bridge = RuntimeBridge(self._private / 'resume.sock',
                                                            self._cfg.model_port, self._cfg.model,
                                                            hermes_resume=True)
                        self._resume_bridge.start()
                    prompt_file = self._private / 'prompt'
                    private_write(prompt_file, prompt)
                    reader, writer = os.pipe()
                    try:
                        process = ManagedSandbox.start(self._command(prompt_file), output=writer)
                        self._process = process
                    except BaseException:
                        os.close(reader)
                        raise
                    finally:
                        os.close(writer)
                with os.fdopen(reader, 'rb', buffering=0) as stream:
                    with self._lock:
                        if self._closed:
                            raise RuntimeError('El chat se ha cerrado')
                        activity = (self._resume_bridge or self._bridge).activity_reader()
                    with activity:
                        result = self._read_result(stream, process, activity)
                with self._lock:
                    if self._closed:
                        raise RuntimeError('El chat se ha cerrado')
                    process.stop()
                    self._process = None
                    prompt_file.unlink()
                    if self._resume_bridge:
                        self._before_turn()
                        if result['events'] or any(m.get('tool_calls') or m['role'] == 'tool'
                                                   for m in result['messages']):
                            raise RuntimeError('Acción inesperada durante la reanudación')
                        self._resume_bridge.close()
                        self._resume_bridge = None
                        (self._private / 'resume.json').unlink()
                    self._has_history = True
                    self._native_session = result['session_id']
                    return result
            except BaseException:
                self.close()
                raise

    def _read_result(self, stream, process, activity):
        data = bytearray()
        while True:
            grant_left = self._grant_deadline - time.monotonic()
            if grant_left <= 0:
                raise RuntimeError('Caducó el permiso del chat durante el turno. Revisa los archivos guardados en /artifacts.')
            ready, _, _ = select.select([stream, activity], [], [], min(grant_left, _TURN_IDLE_SECONDS))
            if not ready and grant_left <= _TURN_IDLE_SECONDS:
                continue
            if not ready:
                finished = 0
                for line in data.splitlines():
                    try:
                        event = strict_json_loads(line)
                    except (ValueError, UnicodeError, RecursionError):
                        continue
                    if isinstance(event, dict) and event.get('type') == 'tool_result':
                        finished += 1
                raise TurnIdleTimeout('El turno se detuvo tras 8 minutos sin actividad de Hermes ni del modelo. '
                                      f'Operaciones de herramienta con resultado recibido: {finished}. '
                                      'Puedes retomar los archivos guardados en /artifacts.')
            if activity in ready and not activity.read(65536):
                raise RuntimeError('Se cerró el puente al modelo local durante el turno')
            if stream in ready:
                part = stream.read(65536)
                if not part:
                    break
                data.extend(part)
                if len(data) > 4 * 1024**2:
                    raise ValueError('La respuesta de Hermes excede el límite')
        if process.wait(timeout=max(0.1, min(_TURN_IDLE_SECONDS, self._grant_deadline - time.monotonic()))) != 0:
            raise RuntimeError('Hermes no completó el turno aislado')
        result = transcript = None
        events = []
        for line in data.splitlines():
            if not line.startswith(b'{'):
                continue
            try:
                event = strict_json_loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(event, dict):
                continue
            if event.get('type') in ('tool_use', 'tool_result'):
                events.append(event)
            if event.get('type') == 'transcript':
                if transcript is not None:
                    raise ValueError('Historial ambiguo')
                transcript = event
            if event.get('type') == 'result':
                if result is not None:
                    raise ValueError('Respuesta ambigua de Hermes')
                result = event
        if (not isinstance(result, dict) or result.get('exit_code') != 0 or result.get('error')
                or not isinstance(result.get('text'), str) or not isinstance(result.get('session_id'), str)
                or not NATIVE_SESSION.fullmatch(result['session_id'])
                or (self._native_session is not None and result['session_id'] != self._native_session)):
            raise RuntimeError('Hermes no confirmó el resultado de la conversación fijada')
        if (not isinstance(transcript, dict) or transcript.get('session_id') != result['session_id']
                or not isinstance(transcript.get('messages'), list) or not transcript['messages']):
            raise RuntimeError('Hermes no confirmó el historial de este turno')
        _history_json(transcript['messages'])
        return {key: result[key] for key in ('session_id', 'text', 'tokens')} | {
            'messages': transcript['messages'], 'events': events}

    def close(self):
        with self._lock:
            self._closed = True
            try:
                if self._grant is not None:
                    if require_broker(*self._broker_args) == self._instance:
                        owner_rpc(*self._broker_args, 'revoke', session=self._grant)
                    self._grant = None
            finally:
                try:
                    if self._process is not None:
                        self._process.stop()
                        self._process = None
                finally:
                    try:
                        if self._resume_bridge is not None:
                            self._resume_bridge.close()
                    finally:
                        self._stack.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
