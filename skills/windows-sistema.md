# Windows: instalar, configurar y arreglar el PC del usuario (Klem nativo, sin WSL)

La terminal es PowerShell (`contexto_proyecto` y el inicio de la conversacion dicen cual). Rutas con `\`, el comando es
`python` (no `python3`). **Cada comando le pide permiso al usuario**: junta en uno lo que va junto, y para leer, buscar o
listar archivos usa las herramientas de archivos, que no preguntan. PowerShell 5.1 no entiende `&&`: encadena con `;`.

## Metodo: diagnosticar antes de tocar
1. Mira el estado real antes de cambiar nada:
   - servicio: `Get-Service NOMBRE`; proceso: `Get-Process NOMBRE`; quien usa un puerto: `Get-NetTCPConnection -LocalPort 8080 -State Listen`
   - errores: `Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2; StartTime=(Get-Date).AddHours(-6)} -MaxEvents 30 | Format-List TimeCreated,ProviderName,Message`
   - discos: `Get-Volume`, `Get-PhysicalDisk | Select FriendlyName,MediaType,HealthStatus`; red: `Get-NetAdapter`, `Test-NetConnection sitio -Port 443`
   - dispositivos con problema: `Get-PnpDevice | Where-Object Status -ne 'OK'`
   - programas: `winget list NOMBRE`
2. Una hipotesis, un cambio, y verifica con el mismo comando del paso 1.
3. Antes de cambiar un archivo del sistema o el registro, di que vas a cambiar y deja copia (`reg export CLAVE archivo.reg`).
4. Al terminar: que estaba mal, que hiciste, como comprobarlo y si hay que reiniciar algo.

## Instalar programas (en este orden)
1. **winget**: `winget search palabra` para el id exacto, y `winget install --id ID -e --accept-source-agreements`. Si trae su
   propio acuerdo de licencia, que lo acepte el usuario.
2. Instalador de la pagina oficial: dile al usuario que es y de donde viene. Que lo abra el.
3. Python: siempre en un venv del proyecto (`python -m venv .venv; .\.venv\Scripts\python -m pip install ...`).
Un programa recien instalado no aparece en el PATH de la terminal que ya estaba abierta.

## Lo que necesita administrador
`Start-Process powershell -Verb RunAs -ArgumentList '-NoExit','-Command','...'`: a el se le abre la ventana de Windows para
aceptar. No recibes la salida: pidele que te la pegue, o escribela a un archivo y leelo. Junta todo en una sola vez.
No apagues Defender, el firewall ni el control de cuentas, y no uses "optimizadores" ni limpiadores de registro.

## Casos comunes
- **NVIDIA**: `nvidia-smi` (driver, VRAM, quien la usa). Los drivers salen de la app de NVIDIA o de nvidia.com.
- **Todo va lento con un modelo cargado**: la VRAM se lleno y el driver usa RAM sin avisar. En el Administrador de tareas,
  Rendimiento > GPU, mira "Memoria de GPU compartida". Se arregla con menos contexto o `klem medir` + Optimizar.
- **Bluetooth o audio**: `Get-PnpDevice -Class Bluetooth`; audifonos con sonido malo: estan en "manos libres" (algo abrio su microfono).
- **Un juego no abre**: verificar archivos en Steam, despues Visual C++ (`winget install Microsoft.VCRedist.2015+.x64`) y el driver.
- **Archivo en uso**: Windows no deja borrar ni reemplazar un archivo abierto: cierra antes el programa que lo tiene.
- **Rutas largas**: `git config --global core.longpaths true`.
- **Klem**: `klem estado`, `klem reiniciar`, y el registro en `orquestador\registros\orquestador.log`.
