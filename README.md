# Androfus for Linux

**15-Module Open-source Bootable USB Creator, Windows/Linux MultiBoot Studio, GParted-style Partitioner, Storage Diagnostics & Hardware USB Suite for Linux.**

Construido en **Python 3 + GTK4 + Libadwaita** con una estética de estación de trabajo sobria (*Graphite & Emerald*), arquitectura segura con **Polkit (`pkexec`)** para no ejecutar jamás la interfaz gráfica como `root`, personalización del nombre de la aplicación, y empaquetado nativo para **Debian / Ubuntu (`apt`)** y **Arch Linux (AUR)**.

---

## Suite completa de 15 módulos dedicados al ecosistema USB

Accesible al 100% desde la interfaz gráfica **GTK4/Libadwaita**, mediante la **TUI a pantalla completa estilo `cfdisk`** (`androfus --menu`) o vía automatización **CLI**:

1. **Grabador USB & Descargador Oficial de Distros:** ISO, IMG, RAW y descompresión automática (`.gz`, `.xz`, `.zst`, `.zip`); instaladores Windows 10/11 (`install.wim` Split + bypass Win11) y Linux; detección automática de SO, UEFI, Legacy BIOS y Secure Boot; persistencia Linux Live (`casper-rw`); verificación SHA-256 posterior; grabación simultánea en varios USB y cálculo de ETA; catálogo de ISOs oficiales.
2. **MultiBoot Studio (GRUB2 & Ventoy):** Creación e inicialización GRUB2 (`UEFI` + `Legacy BIOS`) o integración Ventoy; importación/eliminación individual por categorías; actualización del gestor y menú personalizable; persistencia independiente `.dat` por distro; validación de compatibilidad ISO.
3. **Gestor de Particiones Integrado (estilo GParted):** Mapa visual interactivo Cairo; crear, eliminar, redimensionar, copiar particiones; cambiar etiquetas y UUID; tablas GPT/MBR y conversión segura; gestión de flags, alineación, espacio sin asignar y montaje/desmontaje.
4. **Formateador Avanzado (12 Sistemas de Archivos):** `FAT16`, `FAT32`, `exFAT`, `NTFS`, `EXT2`, `EXT3`, `EXT4`, `Btrfs`, `XFS`, `F2FS`, `UDF` y `Linux Swap`; formateo rápido o sobrescritura completa; tamaño de clúster configurable y borrado seguro (`Zero`, `CSPRNG`, `DoD-3`, `TRIM`).
5. **Diagnóstico de Almacenamiento:** Bloques defectuosos, detección de USB con capacidad falsificada, integridad y comprobación FS, SMART y temperatura, errores de E/S del kernel, análisis de estabilidad/desconexiones y autodiagnóstico.
6. **Benchmarks (estilo CrystalDiskMark / KDiskMark):** Lectura/escritura secuencial y aleatoria 4K, IOPS, latencia, curva sostenida en gráfico en tiempo real, historial persistente y comparación entre dispositivos.
7. **Clonado y Copias de Seguridad:** USB a USB, clonado de particiones, imágenes 1:1 y comprimidas, copias incrementales (`rsync`), rescate tolerante a errores con `.map` reanudable, verificación y backup/restauración de tablas (`sfdisk`).
8. **Recuperación y Reparación:** Carving por firmas (`PNG/JPG/PDF/ZIP/ELF/SQLite`) con previsualización, búsqueda de particiones perdidas, reparación de sistemas de archivos, tablas GPT/MBR y sectores de arranque, con informes de rescate.
9. **Inspector USB:** VID, PID, fabricante, número de serie, versión USB, velocidad negociada, consumo energético (`bMaxPower`), descriptores, interfaces, endpoints, driver del kernel y árbol de hubs USB.
10. **Monitorización USB:** Registro de conexiones/desconexiones, eventos del kernel (`dmesg`), visualización del tráfico R/W en vivo, alertas de errores, historial e exportación de registros.
11. **Seguridad USB & AndroVault Ultra:**
    - **AndroVault Ultra (`.avlt v2`):** Cifrado exclusivo de Androfus en cascada (**ChaCha20-Poly1305 + AES-256-GCM**) con doble KDF (**Scrypt + PBKDF2-HMAC-SHA512**); ningún visor externo de Windows o Android puede abrirlo sin Androfus y la contraseña maestra.
    - **Volúmenes LUKS2** (`cryptsetup`), listas Autorizados/Bloqueados y dispositivos desconocidos, integración **USBGuard**, montaje forense Solo Lectura, antivirus **ClamAV**, verificación de firmas **GPG**, **Vacuna Autorun.inf**, triaje de malware y guardia **BadUSB HID**.
    - **Servidor Wi-Fi USB (HTTP LAN)** con PIN opcional.
12. **Herramientas Avanzadas de Almacenamiento y Limpieza:** Visor hexadecimal de discos e inspector de sectores LBA/tablas/metadatos, comparador binario byte a byte, hashes `MD5 / SHA-256 / SHA-512`, compresor/recortador de imágenes, analizador de espacio, buscador de duplicados SHA-256, limpiador de basura USB y renombrador por lotes.
13. **Comunicación Serie USB (UART):** Detección automática de chipsets (`CH340`, `CP210x`, `FTDI`, `PL2303`), configuración de baudios, bits de datos, paridad y bits de parada, consola y exportación del registro de sesión.
14. **Herramientas para Desarrolladores:** Gestor ADB autorizados, extractor APK, Fastboot, transferencia MTP (`gio`), inspector HID e inspector/generador de reglas y permisos `udev`.
15. **Gestión, Informes y Personalización:** Informes completos en un clic (**PDF, JSON, CSV y TXT**), gestor de tareas simultáneas con cola, scripts seguros, System Self-Test y personalización persistente del nombre de la aplicación.

---

## Seguridad y Protección Polkit
- `/usr/libexec/androfus-helper` (invocado vía `pkexec`) bloquea estrictamente cualquier escritura sobre discos que alojen `/`, `/boot`, `/home` o unidades internas SATA/NVMe.
- **Sin VM/QEMU ni NFC:** Suite centrada al 100% en ingeniería de almacenamiento, diagnóstico y seguridad USB.

---

## Instalación en Debian / Ubuntu / Linux Mint / Pop!_OS (`apt`)

```bash
curl -fsSL https://eloygumo.github.io/Androfus/pubkey.gpg | sudo gpg --dearmor -o /usr/share/keyrings/androfus.gpg
echo "deb [signed-by=/usr/share/keyrings/androfus.gpg] https://eloygumo.github.io/Androfus stable main" | sudo tee /etc/apt/sources.list.d/androfus.list
sudo apt update
sudo apt install androfus
```

### Instalar desde `.deb` local

```bash
sudo apt install ./androfus_1.0.0-1_all.deb
```

---

## Ejecución desde código fuente y CLI

```bash
git clone https://github.com/eloygumo/Androfus.git
cd Androfus
PYTHONPATH=src python3 -m androfus
```

```bash
androfus --menu                        # TUI a pantalla completa estilo cfdisk
androfus --plain-menu                  # Menú interactivo clásico por líneas
androfus help                          # Ayuda completa con comandos y módulos
androfus welcome                       # Banner de bienvenida en verde con pendrive
androfus --list-usb                    # Listar unidades USB extraíbles seguras
androfus --inspect /ruta/a/debian.iso  # Detectar SO, UEFI/BIOS, Secure Boot y WIM
androfus --hash /ruta/a/archivo.iso    # Hashes MD5 / SHA-256 / SHA-512
androfus --compare a.img b.img         # Comparación binaria byte a byte
androfus --report informe.pdf          # Exportar informe completo PDF/JSON/CSV/TXT
androfus --set-name "Mi USB Lab"       # Personalizar el nombre de la aplicación
```

### Tests y construcción del `.deb`

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
./scripts/build_deb.sh
```

---

## Licencia

[GNU General Public License v3.0 (GPL-3.0-or-later)](LICENSE) — Copyright © 2026 [eloygumo](https://github.com/eloygumo/Androfus).
