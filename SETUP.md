# Setup Guide — Windows Workstation

Step-by-step setup of the **CDR Decoding Toolkit** on a fresh Windows 10/11
machine: the command-line tools (Git, Python, GNU Make), a shell, the project
folders, and the Python environment.

> **TL;DR** — open PowerShell in the project folder and run
> `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1`
> (or `make bootstrap` if you already have Make). Then `make sample`.

---

## 0. What you'll end up with

| Tool | Why | Check |
|------|-----|-------|
| **Git** | version control / clone the repo | `git --version` |
| **Python 3.9+** | runs the decoders (`src/*.py`) | `python --version` |
| **GNU Make** | runs the `make …` shortcuts | `make --version` |
| **A shell** | Git Bash *or* PowerShell (both work) | — |
| **.venv** | project-local Python deps (pycrate, duckdb) | `make doctor` |

Folders used by the toolkit:

```
cdrDecoding/
├── source/        # <- you DROP raw CDR files here (git-ignored)
├── data/          # bundled sample AIR CDRs (git-ignored)
├── destination/   # <- decoded output: .json/.txt/.csv + cdr.duckdb (git-ignored)
├── specs/         # format specifications (e.g. DRPL CDRCCN v4.4.pdf)
└── src/           # the decoders & loaders
```

`source/` and `destination/` are git-ignored, so a fresh clone may not contain
them — the bootstrap (and the decoders) create them for you.

---

## 1. Fast path (recommended)

The whole setup is automated by `scripts\bootstrap.ps1`. It installs the tools
with **winget** (the Windows Package Manager, bundled with Windows 10/11),
creates the folders, builds `.venv`, and installs the dependencies. It is safe
to re-run.

1. **Get the project onto the machine** (clone with Git if you already have it,
   or copy/unzip the folder):
   ```powershell
   git clone <REPO_URL> cdrDecoding      # or copy the folder manually
   cd cdrDecoding
   ```

2. **Run the bootstrap** (from the project root, in **PowerShell**):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1
   ```
   …or, if GNU Make is already installed:
   ```powershell
   make bootstrap
   ```

3. **Open a NEW terminal** (so freshly-installed tools are on `PATH`) and verify:
   ```powershell
   make doctor
   ```
   You should see `git`, `make`, `python` versions and `venv: OK`.

Jump to [§5 First run](#5-first-run). If winget is missing or you prefer to do
it by hand, follow the manual steps below.

---

## 2. Manual install (step by step)

### 2.1 Ensure winget is available
winget ships with Windows 11 and recent Windows 10. Check:
```powershell
winget --version
```
If it's missing, install **App Installer** from the Microsoft Store
(<https://aka.ms/getwinget>), then reopen PowerShell.

### 2.2 Install Git
```powershell
winget install --exact --id Git.Git --accept-package-agreements --accept-source-agreements
```
Git also provides **Git Bash**, a Unix-like shell you can use instead of PowerShell.

### 2.3 Install Python 3
```powershell
winget install --exact --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
```
> During install, Python is added to `PATH` automatically via winget. If
> `python` isn't found afterwards, open a **new** terminal.

### 2.4 Install GNU Make
```powershell
winget install --exact --id ezwinports.make --accept-package-agreements --accept-source-agreements
```
If that package is unavailable, use `winget install --exact --id GnuWin32.Make`
(or install [Chocolatey](https://chocolatey.org/install) and run `choco install make`).

### 2.5 Close and reopen your terminal
This refreshes `PATH` so `git`, `python`, and `make` are all visible. Verify:
```powershell
git --version
python --version
make --version
```

### 2.6 Create the working folders
```powershell
mkdir source, destination      # PowerShell
# (Git Bash: mkdir -p source destination)
```

### 2.7 Create the virtual environment & install dependencies
```powershell
make install
```
This runs `python -m venv .venv` and installs `pycrate` + `duckdb` from
`requirements.txt` into the project-local `.venv` (your system Python stays clean).

---

## 3. Choosing a shell

Either works — the toolkit is tested on both:

- **PowerShell** (built into Windows): run commands as shown above.
- **Git Bash** (installed with Git): Unix-style shell; handy for `ls`, `grep`, etc.
  The `Makefile` auto-detects Windows and uses `.venv/Scripts/python.exe` either way.

Open a shell **in the project folder**: in File Explorer, Shift-right-click the
`cdrDecoding` folder → *Open in Terminal* / *Open PowerShell window here*.

---

## 4. Add your data

Put raw CDR files where the toolkit looks for them (both git-ignored so real
subscriber data never gets committed):

- **AIR** files → `data/` (the bundled samples already live here) or `source/`.
- **CCN** files → `source/` (e.g. `source/CCNCDR44-…`).

---

## 5. First run

```powershell
make sample     # decode the bundled AIR sample  -> destination/*.{json,txt,csv}
make ccn        # decode the bundled CCN sample   -> destination/ + destination/ccn/
make duckdb     # load all decoded CSVs into destination/cdr.duckdb
make query SQL="SELECT record_type, count(*) FROM ccn GROUP BY 1"
make duck       # web SQL viewer (add PORT=8777 if port 8000 is busy)
```

Run `make help` any time to list every command.

---

## 6. Troubleshooting

| Symptom | Fix |
|---------|-----|
| `make: command not found` | Make isn't on `PATH` yet — open a **new** terminal, or re-run §2.4, then `make doctor`. |
| `python`/`git` not found after install | winget updated `PATH`; **close and reopen** the terminal. |
| `scripts\bootstrap.ps1 cannot be loaded … execution policy` | Run it with `-ExecutionPolicy Bypass` as shown, or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| `winget` not recognised | Install **App Installer** from the Microsoft Store (<https://aka.ms/getwinget>). |
| Port 8000 already in use (viewer) | Use a different port: `make duck PORT=8777` / `make train PORT=8777`. |
| `pip` SSL / proxy errors | Configure your corporate proxy, or `pip install --proxy http://host:port -r requirements.txt`. |
| Need to start clean | `make clean` (removes decoded output) or delete `.venv` and re-run `make install`. |

Verify the whole setup at once:
```powershell
make doctor
```
