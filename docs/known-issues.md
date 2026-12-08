# Known issues

- The queue test job (run-project-tests.ps1) runs bare `python`, which is not the go-study conda env here (exit 9009). Run tests inline with `conda run -n go-study python -m pytest -q` until the runner is pointed at the env.
- `conda run -n go-study python -c "<multi-line script>"` fails (conda cannot pass newlines). Call the env's own `python.exe` (under the conda base's `envs\go-study\`) or write the script to a file.
- katagotraining.org answers 403 to Python's default User-Agent; `gostudy.sources.Http` sends `go-study-updater`. Its networks API ignores `page_size` and `ordering`: the full list is about 50 pages of 20 and takes about 35 s to read.
- A KataGo release may ship only some builds (v1.18.2 had CUDA builds only), so each backend takes its own newest release (`sources.latest_builds`).
- The Windows CUDA and TensorRT builds do not start on this PC (exit 0xC0000135, a DLL not found): they need CUDA and cuDNN (or TensorRT) libraries installed system-wide, which this project does not do. OpenCL and DirectML run with the NVIDIA driver alone.
- The DirectML build stops at once unless the config sets `onnxProvider=directml`; the updater passes it with `-override-config`.
- The OpenCL build tunes itself the first time it meets a network width: about 6 minutes per width on this PC, stored in `KataGoData\opencltuning\` inside that build's folder. So a first install, and a weekly run that brings a new build, take several minutes longer than the benchmark itself.
- KataGo resolves relative `-config`/`-model` paths against its working directory, which is the build folder: `gostudy.katago` always passes absolute paths.
- The personal-detail scan reads any 24+ character run of letters, digits and underscores with a digit in it as a token, so a test name like `test_bs50_and_...` fails it. Keep digits out of long identifiers. And `pytest ... | tail` hides pytest's exit code in a `&&` chain: run the scan on its own before committing.
