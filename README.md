# Androfus for Linux

**Open-source bootable USB creator, Windows/Linux MultiBoot studio, disk lab & UART/ADB toolkit for Linux.**

Construido en **Python 3 + GTK4 + Libadwaita** con estética oscura *Obsidian Emerald*, arquitectura segura con **Polkit (`pkexec`)** para nunca ejecutar la interfaz gráfica como `root`, y empaquetado nativo para **Debian / Ubuntu (`apt`)** y **Arch Linux (AUR)**.

---

## Características (v1.0)

- **Grabador ISO a USB:**
  - **Modo Imagen RAW (DD):** escritura directa bloque a bloque para Debian, Ubuntu, Fedora, Arch, Kali, Tails, Clonezilla, SystemRescue y archivos `.img`, con velocidad en tiempo real y verificación SHA-256 opcional.
  - **Modo Windows 10/11 (UEFI/BIOS):** particionado GPT/MBR, división automática de `sources/install.wim` > 4 GiB (`wimtools` o partición dual NTFS + EFI) e inyección opcional de `autounattend.xml` (bypass TPM 2.0, Secure Boot, RAM y cuenta Microsoft).
- **Androy MultiBoot Studio:**
  - Prepara cualquier pendrive con tabla GPT + BIOS Boot + EFI GRUB2 (`x86_64-efi` + `i386-pc`) + partición de datos (`exFAT` / `FAT32` / `NTFS` / `ext4`).
  - Menú `grub.cfg` dinámico que detecta automáticamente todas las ISOs dentro de `/isos/` sin tener que volver a formatear.
  - Gestor visual para añadir o eliminar ISOs directamente desde la interfaz.
- **Laboratorio de Discos y Verificador:**
  - Formateador USB en **exFAT, FAT32, NTFS y ext4** (GPT o MBR, rápido o limpieza profunda).
  - Verificador de integridad **SHA-256 / SHA-512 / MD5 / SHA-1** con comparador instantáneo.
  - Escáner de sectores defectuosos en modo solo lectura y clonador **1:1 a `.img`**.
- **Laboratorio Hardware:**
  - **Consola Serial UART** (`/dev/ttyUSB*`, `/dev/ttyACM*`, CH340, CP2102, FTDI, Arduino, ESP32) con soporte `pyserial` y fallback nativo POSIX `termios` + vista HEX.
  - **Panel ADB & Fastboot** con detección automática de dispositivos, info rápida (`getprop`), instalación de APKs, reinicio a Recovery/Bootloader y consola de comandos.
- **Experiencia de bienvenida y menú en terminal (`apt` + CLI + GUI):**
  - Al instalar con `apt`, `debian/postinst` muestra un **mensaje de bienvenida en verde** (en inglés) con el logo de Androfus y los comandos rápidos.
  - Pantalla de bienvenida Obsidian Emerald la primera vez que abres la interfaz gráfica (accesible siempre desde el menú `Welcome Screen`).
  - `androfus help` muestra la guía completa desde la terminal y `androfus --menu` abre un menú interactivo completo por consola (que también arranca automáticamente en SSH/entornos sin entorno gráfico).
- **Protección de discos del sistema:**
  - Tanto la UI como `/usr/libexec/androfus-helper` validan estrictamente mediante `lsblk` que el destino sea un dispositivo USB/extraíble y rechazan cualquier disco que contenga `/`, `/boot`, `/home` o almacenamiento interno.

---

## Instalación en Debian / Ubuntu / Linux Mint / Pop!_OS (`apt`)

Una vez publicado el primer release en GitHub Pages (`git tag v1.0.0 && git push origin v1.0.0`):

```bash
curl -fsSL https://eloygumo.github.io/Androfus/pubkey.gpg | sudo gpg --dearmor -o /usr/share/keyrings/androfus.gpg
echo "deb [signed-by=/usr/share/keyrings/androfus.gpg] https://eloygumo.github.io/Androfus stable main" | sudo tee /etc/apt/sources.list.d/androfus.list
sudo apt update
sudo apt install androfus
```

### Instalar desde un `.deb` descargado de Releases

```bash
sudo apt install ./androfus_1.0.0-1_all.deb
```

---

## Ejecución desde código fuente (desarrollo)

```bash
git clone https://github.com/eloygumo/Androfus.git
cd Androfus
PYTHONPATH=src python3 -m androfus
```

### Comandos CLI rápidos y menú interactivo

```bash
androfus --menu                # Menú interactivo en terminal
androfus help                  # Ayuda completa con módulos y consejos
androfus welcome               # Banner de bienvenida en verde
androfus --list-usb            # Listar unidades USB extraíbles seguras
androfus --inspect /ruta/a/debian.iso
androfus --hash /ruta/a/debian.iso
```

### Tests y construcción del `.deb` en local

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
./scripts/build_deb.sh
```

---

## Empaquetado y publicación en `apt` / PPA / Debian Oficial / AUR

Consulta la guía paso a paso en [PACKAGING.md](PACKAGING.md).

## Licencia

Distribuido bajo licencia **GNU General Public License v3.0 or later (GPL-3.0-or-later)**. Ver [LICENSE](LICENSE).
