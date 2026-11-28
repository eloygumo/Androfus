# Androfus for Linux

**Open-source bootable USB creator, Windows/Linux MultiBoot studio, disk lab & UART/ADB toolkit for Linux.**

Construido en **Python 3 + GTK4 + Libadwaita** con estética oscura *Obsidian Emerald*, arquitectura segura con **Polkit (`pkexec`)** para nunca ejecutar la interfaz gráfica como `root`, y empaquetado nativo para **Debian / Ubuntu (`apt`)** y **Arch Linux (AUR)**.

---

## Suite completa de herramientas (23 módulos nativos en Linux)

Organizada en una barra lateral con buscador (`Adw.NavigationSplitView`) y accesible también al 100% desde la terminal con `androfus --menu`:

### 1. Arranque e Imágenes
- **Grabador ISO a USB:** Modo RAW (`DD`) con verificación SHA-256 opcional + Modo Windows 10/11 (`GPT`/`MBR`, split automático de `install.wim` > 4 GiB y bypass `autounattend.xml` de TPM 2.0 / RAM / Secure Boot / NRO).
- **Androy MultiBoot Studio:** `GPT` + BIOS Boot + EFI GRUB2 (`x86_64-efi` + `i386-pc`) + menú dinámico `/isos/*.iso` y gestor gráfico de ISOs.
- **Descargador oficial de ISOs:** Catálogo directo HTTPS (Debian, Ubuntu, Mint, Fedora, Arch, Kali, Tails, Clonezilla, SystemRescue, GParted).
- **AndroBox VM (`QEMU/KVM`):** Arranca cualquier ISO o pendrive USB dentro de una máquina virtual antes de reiniciar el PC.
- **Ghost Mounter & Image Shrinker:** Montaje forense `loop,ro` y compresión/recorte de imágenes (`zstd`, `xz`, `gzip`, `trim`).

### 2. Discos y Forense
- **Formateador USB:** `exFAT`, `FAT32`, `NTFS` y `ext4` (GPT o MBR, rápido o limpieza profunda).
- **Particionador de Discos:** Inspector `lsblk`/`blkid`, creación de tablas GPT/MBR y añadir/eliminar particiones.
- **Visor Hex de Sectores:** Lectura LBA hexadecimal con decodificador de firmas (`MBR 0x55AA`, `GPT EFI PART`, `FAT32`, `NTFS`, `exFAT`, `ext4`, `ISO9660`).
- **Benchmark Pro & Detector de USB Falso:** Velocidad secuencial real `MiB/s` y verificación criptográfica anti-falsificación de capacidad.
- **Escáner Bad-Sectors, Clonador 1:1 a `.img` y Verificador SHA-256 / SHA-512 / MD5 / SHA-1.**
- **Borrado Seguro (Data Wiper):** Ceros, aleatorio CSPRNG, DoD 3-pasadas y sobrescritura de espacio libre.

### 3. Utilidades de Almacenamiento
- **Analizador de almacenamiento:** Desglose por categorías, carpetas y archivos más pesados.
- **Buscador de duplicados:** Agrupación por tamaño + SHA-256 y borrado selectivo.
- **Limpiador de basura USB:** Elimina `.DS_Store`, `._*`, `Thumbs.db`, `desktop.ini`, `.Trashes`, `$RECYCLE.BIN`.
- **Renombrado por lotes:** Prefijos, sufijos, buscar/reemplazar, mayúsculas y numeración con vista previa.

### 4. Seguridad y Red
- **AndroVault AES-256:** Cifrado/descifrado **AES-256-GCM** (`.avlt` con PBKDF2-SHA256 600k iteraciones, archivos o carpetas enteras).
- **Vacuna Autorun & Malware Triage:** Inmunizador `autorun.inf/`, escáner de dobles extensiones/scripts y cuarentena `0400`.
- **BadUSB Guard:** Inspector de dispositivos USB HID (Clase `03`) + monitor `udev` en tiempo real.
- **Servidor Wi-Fi USB (HTTP):** Comparte tu USB o carpeta en la red local con PIN opcional.

### 5. Hardware, Kernel y NFC
- **Consola Serial UART**, **Panel ADB/Fastboot + Extractor de APKs**.
- **Inspector USB (`sysfs` VID:PID / bMaxPower), Historial USB y Kernel Monitor (`dmesg` + `udevadm`).**
- **Energía/Térmica (`thermal_zone` / `power_supply`) & System Self-Test (Auto-Triage).**
- **Script Runner** (presets de diagnóstico y Bash local).
- **Suite NFC Linux:** Detección de lectores USB (`ACR122U`, `PN532`, `PC/SC`, `libnfc`) + codificador/decodificador **NDEF URI/Texto**.

### Bienvenida, TUI a pantalla completa y protección Polkit
- **Mensaje de bienvenida en verde al instalar con `apt` (`debian/postinst`):** incluye el pendrive verde de Androfus y comandos rápidos.
- **TUI a pantalla completa estilo `cfdisk` (`androfus --menu`):** interfaz `curses` verde esmeralda que ocupa toda la terminal con paneles laterales, salida en vivo y atajos de teclado (`--plain-menu` para modo texto clásico), además de guía completa (`androfus help`).
- **Protección de discos del sistema:** `/usr/libexec/androfus-helper` (invocado vía `pkexec`) bloquea estrictamente discos que alojen `/`, `/boot`, `/home` o almacenamiento interno.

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
androfus --menu                # TUI a pantalla completa estilo cfdisk
androfus --plain-menu          # Menú interactivo clásico por líneas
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
