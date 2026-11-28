# Guía de Empaquetado y Publicación de Androfus (`apt`, PPA, Debian Oficial y AUR)

Este repositorio incluye toda la infraestructura necesaria para distribuir **Androfus** como paquete nativo en Linux.

---

## 1. Tu propio repositorio APT en GitHub Pages (funciona hoy mismo)

El workflow `.github/workflows/release-apt.yml` compila el `.deb` en Debian Trixie, lo valida con `lintian`, crea el Release en GitHub y publica un repositorio **APT firmado con GPG** en `https://eloygumo.github.io/Androfus`.

### Configuración única (solo la primera vez):

1. Genera una clave GPG dedicada para firmar tu repositorio APT:
   ```bash
   ./scripts/setup_gpg_apt.sh
   ```
2. En GitHub → `Settings` → `Pages` → **Build and deployment → Source**: selecciona **GitHub Actions**.
3. En GitHub → `Settings` → `Secrets and variables` → `Actions` → crea el secreto **`GPG_PRIVATE_KEY`** pegando la clave generada por el script (y borra `/tmp/androfus_apt_gpg_private.asc`).
4. Publica la primera versión:
   ```bash
   git tag v1.0.0
   git push origin v1.0.0
   ```

A partir de ese momento, cualquiera en Debian, Ubuntu, Mint o Pop!_OS puede instalarlo con:
```bash
curl -fsSL https://eloygumo.github.io/Androfus/pubkey.gpg | sudo gpg --dearmor -o /usr/share/keyrings/androfus.gpg
echo "deb [signed-by=/usr/share/keyrings/androfus.gpg] https://eloygumo.github.io/Androfus stable main" | sudo tee /etc/apt/sources.list.d/androfus.list
sudo apt update && sudo apt install androfus
```

---

## 2. Publicar un PPA en Launchpad (para `add-apt-repository` en Ubuntu)

1. Crea una cuenta en [launchpad.net](https://launchpad.net/), sube tu clave GPG pública y crea un PPA llamado `androfus`.
2. Instala las herramientas Debian/Ubuntu de subida:
   ```bash
   sudo apt install devscripts debhelper dh-python pybuild-plugin-pyproject dput
   ```
3. Cambia la distribución en `debian/changelog` a la serie de Ubuntu (ej. `noble`), firma el paquete fuente y súbelo:
   ```bash
   debuild -S -sa
   dput ppa:eloygumo/androfus ../androfus_1.0.0-1_source.changes
   ```

---

## 3. Entrar en los repositorios oficiales de Debian y Ubuntu (`apt install androfus` directo)

Este proyecto está diseñado desde el día 1 para cumplir la política oficial de Debian (GPL-3.0, Python puro + GTK4/Libadwaita del sistema, cero blobs binarios, página `man`, DEP-5 `debian/copyright`, `lintian` limpio):

1. **Abre un bug ITP (*Intent To Package*)** en Debian contra `wnpp` con `reportbug wnpp` (indicando el nombre `androfus`, licencia GPL-3.0+ y URL `https://github.com/eloygumo/Androfus`).
2. **Cambia el formato fuente a `3.0 (quilt)`** en `debian/source/format` y crea el tarball upstream `../androfus_1.0.0.orig.tar.gz` desde el tag `v1.0.0`.
3. **Valida en un entorno limpio** con `sbuild` / `pbuilder` y `lintian --pedantic --info`.
4. **Sube el paquete fuente a [mentors.debian.net](https://mentors.debian.net/)** usando `dput mentors ../androfus_1.0.0-1_source.changes`.
5. **Envía un RFS (*Request For Sponsorship*)** a `debian-mentors@lists.debian.org` para que un Debian Developer lo revise y lo suba a Debian `unstable` → `testing` → Debian estable (y Ubuntu lo sincronizará automáticamente en `universe`).

---

## 4. Arch Linux / SteamOS / Manjaro (AUR)

El archivo listo para subir al AUR está en `packaging/aur/PKGBUILD`. Solo hay que actualizar `sha256sums` tras crear el tag `v1.0.0` en GitHub (`updpkgsums && makepkg --printsrcinfo > .SRCINFO`) y subirlo al repositorio Git del AUR.
