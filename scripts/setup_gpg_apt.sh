#!/usr/bin/env bash
set -euo pipefail

# Helper script to generate a dedicated GPG key for signing the Androfus APT repository
# and show the exact steps to save it in GitHub Actions Secrets.

NAME="eloygumo (Androfus APT Repository)"
EMAIL="174521841+eloygumo@users.noreply.github.com"

echo "==> Generando clave GPG dedicada para firmar tu repositorio APT..."
gpg --batch --passphrase "" --quick-generate-key "$NAME <$EMAIL>" rsa4096 sign 3y

KEY_ID="$(gpg --list-secret-keys --with-colons "$EMAIL" | awk -F: '/^sec/ {print $5; exit}')"
echo "==> Clave creada: $KEY_ID"

OUT_PRIV="/tmp/androfus_apt_gpg_private.asc"
gpg --armor --export-secret-keys "$KEY_ID" > "$OUT_PRIV"
chmod 600 "$OUT_PRIV"

cat <<EOF

=====================================================================
 SIGUIENTES PASOS PARA ACTIVAR TU REPOSITORIO APT EN GITHUB PAGES
=====================================================================

1. Ve a GitHub -> https://github.com/eloygumo/Androfus/settings/pages
   En "Build and deployment -> Source", selecciona: GitHub Actions

2. Ve a GitHub -> https://github.com/eloygumo/Androfus/settings/secrets/actions
   Crea un nuevo secreto llamado:
     GPG_PRIVATE_KEY
   Y pega dentro el contenido completo de:
     $OUT_PRIV
   (O, si tienes gh CLI logueado:
     gh secret set GPG_PRIVATE_KEY < "$OUT_PRIV" )

3. Borra el archivo temporal después de subir el secreto:
     rm -f "$OUT_PRIV"

4. Publica tu primera versión para disparar la creación del repo APT:
     git tag v1.0.0
     git push origin v1.0.0

En ~2 minutos tendrás tu repositorio APT vivo en:
  https://eloygumo.github.io/Androfus/
=====================================================================
EOF
