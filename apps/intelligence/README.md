# NOVA Intelligence Service

Python 3.13 intelligence runtime for NOVA, supervised by the Rust/Tauri desktop host over versioned NDJSON stdin/stdout IPC.

## Development Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Running Standalone (for IPC debugging)

```powershell
.\.venv\Scripts\python.exe -m nova
```

All protocol messages are emitted as UTF-8 NDJSON on `stdout`. All logs are written strictly to `stderr`.
