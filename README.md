Project layout

- `src/cooking_api_server/` - application package
- `tests/` - pytest tests (no Postgres or Ollama needed)
- `pyproject.toml` - package metadata and dependencies
- `requirements.txt` - pinned versions, used as install constraints

Install (Python 3.11+), from the project root inside a virtual environment

pip install -e ".[dev]" -c requirements.txt

Configure the database: copy `.env.example` to `.env` and fill in the values. Never commit `.env`.

Set `shared_path` in `.env` to an existing folder, with forward slashes on Windows too (e.g. `C:/projects/cooking-shared`). Extracted images are stored in its `data/` subfolder. The image classifier service must be able to read the same folder.

If the database was created before passwords were hashed, stop the server, back up the database and migrate it once. The first command only shows what would change

python -m cooking_api_server.migrate_users
python -m cooking_api_server.migrate_users --apply

Create the local HTTPS certificate with [mkcert](https://github.com/FiloSottile/mkcert) (writes `localhost+1.pem` and `localhost+1-key.pem`, which git ignores)

mkcert -install
mkcert localhost 127.0.0.1

Run the tests

pytest

The command to run (from the project root, so that `.env` and the certificates are found)

uvicorn cooking_api_server.main:app --host 0.0.0.0 --port 8027 --ssl-certfile ./localhost+1.pem --ssl-keyfile ./localhost+1-key.pem

Other modules are run with `-m`, e.g.

python -m cooking_api_server.llm_title_benchmark

For Ollama response time improvement, on Windows PowerShell

[System.Environment]::SetEnvironmentVariable('OLLAMA_FLASH_ATTENTION', '1', 'User')
[System.Environment]::SetEnvironmentVariable('OLLAMA_KV_CACHE_TYPE', 'q8_0', 'User')
[System.Environment]::SetEnvironmentVariable('NUM_BATCH', '2048', 'User')
[System.Environment]::SetEnvironmentVariable('CUDA_VISIBLE_DEVICES', '0', 'User')

Upgrade yt-ldp regularly to avoid the Access Denied issue while downloading the frame for a video

pip install --upgrade yt-dlp