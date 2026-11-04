# Instalar mods de juegos en este PC (Linux, Steam con Proton)

Para INSTALAR mods que ya existen. Para programar un mod: skills `minecraft-fabric` y `unity-mods`.

## Antes de tocar nada
1. Que juego, que version del juego, de donde es (Steam, Prism, otro launcher) y que mods quiere.
2. Encuentra la carpeta real del juego (no la supongas):
   - Steam (este PC): `~/.steam/steam/steamapps/common/<Juego>`; otras bibliotecas en
     `~/.steam/steam/steamapps/libraryfolders.vdf`. El appid sale en `steamapps/appmanifest_<appid>.acf`.
   - Juego de Windows con Proton: sus "Documentos"/AppData estan en
     `~/.steam/steam/steamapps/compatdata/<appid>/pfx/drive_c/users/steamuser/` (AppData/..., Documents/My Games/...).
3. Lee la pagina del mod (leer_pagina): version del juego que pide, dependencias (BepInEx, MelonLoader, SKSE, Fabric
   API...), y DONDE van los archivos. Si no calza con la version del juego, dilo antes de instalar.
4. Respaldo: copia la carpeta que vas a cambiar (`cp -a Mods Mods.antes-klem`) o anota que archivos agregas.
   Borrar esta bloqueado: para "desinstalar" un mod se MUEVE a `<carpeta>_desactivados/`.

## Bajar los archivos
- Modrinth (Minecraft y otros, API abierta): `https://api.modrinth.com/v2/project/<slug>/version?game_versions=["1.21.1"]&loaders=["fabric"]`
  da la url del .jar exacta para esa version; baja tambien las dependencias "required".
- Thunderstore (Lethal Company, Valheim, Risk of Rain 2...): cada paquete tiene descarga directa .zip y su manifest.json
  lista dependencias; muchos necesitan BepInEx (paquete BepInExPack).
- Nexus Mods y CurseForge piden cuenta para bajar: dile al usuario que lo baje el (boton "Manual download") a
  ~/Descargas y tu sigues desde ahi.
- Siempre `curl -L -o ~/Descargas/<archivo> <url>`; nunca `curl | sh`, nunca ejecutar un .exe/.bat que venga en el mod
  sin decir que es. Descomprimir: `unzip`, `7z x` (paquete p7zip-full) o `unrar x`, a una carpeta temporal primero, mira
  la estructura (`find . -maxdepth 3`) y despues copia a la carpeta del juego.

## Casos comunes
- **BepInEx con Proton** (juegos Unity): descomprime BepInEx en la carpeta del juego (junto al .exe) y el usuario pone en
  Steam > juego > Propiedades > Opciones de lanzamiento: `WINEDLLOVERRIDES="winhttp=n,b" %command%`. Abre el juego una
  vez (crea BepInEx/plugins) y los mods (.dll) van en `BepInEx/plugins/`. Log: `BepInEx/LogOutput.log`.
- **MelonLoader**: igual, con `WINEDLLOVERRIDES="version=n,b" %command%`; mods en `Mods/`.
- **Minecraft**: recomienda Prism Launcher (`sudo -n klem-instalar flatpak org.prismlauncher.PrismLauncher`, necesita
  Flathub) o el .tar.gz de prismlauncher.org. Instancia con el loader (Fabric/Forge/NeoForge) y version exactos; los .jar
  van en `<instancia>/minecraft/mods/`. Prism tambien instala desde Modrinth/CurseForge en su propia ventana.
- **Blade & Sorcery** (PCVR por Steam): `.../Blade & Sorcery/BladeAndSorcery_Data/StreamingAssets/Mods/<Mod>/` (cada mod
  con su manifest.json). Revisa que el mod sea de la misma version del juego (U12, 1.0...).
- **Skyrim/Fallout y juegos con muchos mods**: lo mas facil en Linux es Vortex/MO2 con Proton (Steam Tinker Launch) o
  Limo; avisale que es largo y propone hacerlo por pasos.
- Mods de Windows que son "instaladores .exe": se pueden correr con el Proton del juego usando `protontricks-launch
  --appid <appid> instalador.exe` (paquete protontricks); pregunta antes.

## Al terminar
Di que instalaste, donde, que respaldo dejaste, y como probarlo (abrir el juego; donde mirar el log si no carga). Si
algo necesita un paso del usuario (opciones de lanzamiento, iniciar sesion en Nexus), dale el texto exacto para copiar.
