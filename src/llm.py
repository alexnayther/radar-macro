"""Llamadas a Claude usando tu suscripción, a través de Claude Code en modo headless (`claude -p`).

No usa la API de Anthropic ni ANTHROPIC_API_KEY: corre el CLI `claude` ya logueado en esta PC.
"""
import json
import os
import shutil
import subprocess
import tempfile

TIMEOUT = 600  # 10 minutos
MODELO_POR_DEFECTO = "sonnet"

# Variables que harían que Claude Code use la API paga (o que se crea anidado) en vez de la suscripción
_SIN_HEREDAR = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE"}


def _ejecutable():
    exe = (shutil.which("claude") or shutil.which("claude", path=os.path.expanduser("~/.local/bin"))
           or os.path.expanduser(r"~\.local\bin\claude.exe"))
    if not os.path.exists(exe):
        raise RuntimeError("No encontré el comando 'claude'. Instalá Claude Code e iniciá sesión con `claude`.")
    return exe


def preguntar(sistema, contenido, modelo=MODELO_POR_DEFECTO):
    """Manda `contenido` (por stdin) con el prompt de sistema `sistema` y devuelve el texto de la respuesta."""
    # En GitHub Actions la suscripción llega como CLAUDE_CODE_OAUTH_TOKEN (claude setup-token): se conserva.
    env = {k: v for k, v in os.environ.items()
           if k not in _SIN_HEREDAR and (not k.startswith("CLAUDE_CODE_") or k == "CLAUDE_CODE_OAUTH_TOKEN")}
    with tempfile.TemporaryDirectory() as tmp:  # carpeta vacía: no carga CLAUDE.md ni config del proyecto
        archivo_sistema = os.path.join(tmp, "sistema.txt")
        with open(archivo_sistema, "w", encoding="utf-8") as f:
            f.write(sistema)
        cmd = [_ejecutable(), "-p", "--model", modelo or MODELO_POR_DEFECTO,
               "--system-prompt-file", archivo_sistema,
               "--tools", "",               # sin herramientas: solo responder
               "--strict-mcp-config",       # sin servidores MCP
               "--no-session-persistence",
               "--output-format", "text"]
        r = subprocess.run(cmd, input=contenido, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TIMEOUT, cwd=tmp, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"claude -p falló (código {r.returncode}): {(r.stderr or r.stdout).strip()[:500]}")
    texto = r.stdout.strip()
    if not texto:
        raise RuntimeError("claude -p devolvió una respuesta vacía")
    return texto


def pedir_json(sistema, contenido, modelo=MODELO_POR_DEFECTO):
    """preguntar() + parseo del JSON de la respuesta."""
    txt = preguntar(sistema, contenido, modelo)
    if "{" not in txt:
        raise ValueError(f"Respuesta sin JSON: {txt[:200]}")
    try:
        return json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except ValueError:
        # texto (o un segundo bloque) después del JSON: se toma solo el primer objeto completo
        return json.JSONDecoder().raw_decode(txt[txt.index("{"):])[0]
