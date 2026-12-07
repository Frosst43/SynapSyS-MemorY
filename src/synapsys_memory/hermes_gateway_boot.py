"""Entry inside the Hermes interpreter, invoked by the owner's verified Memory launcher."""
import atexit
import json
from pathlib import Path
import sys


def main():
    root = Path(sys.argv[1])
    facts = Path(sys.argv[2])
    sys.path.insert(0, str(root))
    from hermes_cli._startup_fast import project_root_str
    from hermes_cli.runtime_state import lease_generation

    if Path(project_root_str()) != root:
        raise RuntimeError("Hermes no ha elegido el checkout del gateway verificado")
    lease = lease_generation(Path(sys.prefix))
    atexit.register(lease)
    if json.loads(facts.read_bytes())["packages"]["venv"]["environment"] != sys.prefix:
        raise RuntimeError("La instalación de Hermes cambió durante el arranque")
    from hermes_cli.main import main as hermes_main
    sys.argv[:] = ["hermes", "gateway", "run"]
    return hermes_main()


if __name__ == "__main__":
    sys.exit(main())
