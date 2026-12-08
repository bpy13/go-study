# Known issues

- The queue test job (run-project-tests.ps1) runs bare `python`, which is not the go-study conda env here (exit 9009). Run tests inline with `conda run -n go-study python -m pytest -q` until the runner is pointed at the env.
