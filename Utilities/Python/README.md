# Processing the Verification and Validation Cases

This folder contains Python scripts that read the output of the CFAST verification and validation cases and create figures for the CFAST Manuals. Before running these scripts, run the [verification cases](https://github.com/firemodels/cfast/tree/master/Verification/scripts) and the [validation cases](https://github.com/firemodels/cfast/tree/master/Validation/scripts).

Use the shared FDS Python environment for CFAST and the other Firemodels repositories. Keep it active when moving between repositories; no environment switch or separate `fdsplotlib` installation is needed. Keep an FDS checkout beside CFAST for the shared utilities. Keep CFAST's `.github/requirements.txt` synchronized with FDS's package list and pins. FDS's editable utility entry is the only exception: CFAST's fallback setup scripts install `fdsplotlib` separately from the sibling `fds/Utilities/Python` directory. The scripts install CFAST's own requirements and reinstall when that manifest changes.

CFAST CI prefers the sibling `fds/.github/fds_python_env` environment; `CFAST_CI_PYTHON` explicitly overrides that selection. CI provisions the CFAST-specific fallback only when the FDS environment is unavailable. For a fresh Windows fallback, use 64-bit Python 3.12 with the current requirements. Run `python Utilities/Python/setup_python_env.py` from the CFAST root, then activate it in PowerShell with `.\.github\cfast_python_env\Scripts\Activate.ps1` or run its `Scripts\python.exe` directly. The Python setup script does not activate the calling shell. The existing shell, PowerShell, and batch entry points are still available.

After the V&V cases have completed and the environment is active, run:
```
python CFAST_verification_script.py
python CFAST_validation_script.py
```
After these scripts have completed, you can compile the [CFAST Manuals](https://github.com/firemodels/cfast/tree/master/Manuals).
