#!/usr/bin/env bash
# Toopdf CLI bir qatorli o'rnatuvchi — Linux & macOS uchun.
# Ishlatish:  bash install.sh    yoki    curl -fsSL <url>/install.sh | bash
set -euo pipefail

echo "==> Toopdf CLI o'rnatilmoqda..."

# 1) Python topish (3.10+)
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
    echo "XATO: Python 3 topilmadi. Avval python3 o'rnating (>=3.10)." >&2
    exit 1
fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || {
    echo "XATO: Python versiyasi 3.10+ bo'lishi kerak (topilgan: $("$PY" -V))." >&2
    exit 1
}

# 2) Virtualenv ichiga o'rnatish (tizemga zarar bermaydi, xavfsiz usul)
VENV_DIR="${TOOPDF_VENV:-$HOME/.toopdf/venv}"
echo "==> Virtual muhit yaratilmoqda: $VENV_DIR"
"$PY" -m venv "$VENV_DIR"
# shellcheck disable=SC1091
. "$VENV_DIR/bin/activate"

echo "==> Paketlar o'rnatilmoqda (pip)..."
pip install --upgrade pip --quiet
if [ -d "$(dirname "$0")/src" ]; then
    pip install -e "$(cd "$(dirname "$0")" && pwd)" --quiet
else
    pip install toopdf --quiet
fi

# 3) PATH'ga qo'shish simlink orqali
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "$VENV_DIR/bin/toopdf" "$BIN_DIR/toopdf"

echo ""
echo "✅ Tayyor! Versiya tekshiruvi:"
toopdf --version || "$BIN_DIR/toopdf" --version

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        echo ""
        echo "⚠️  $BIN_DIR PATH'da yo'q. Ushbu qatorni ~/.bashrc yoki ~/.zshrc ga qo'shing:"
        echo "    export PATH=\"\$HOME/.local/bin:\$PATH\""
        ;;
esac
