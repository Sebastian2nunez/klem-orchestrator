# Crear mods (cualquier juego): averiguar el motor, elegir la herramienta y no romper nada

Para PROGRAMAR o armar un mod. Instalar mods ya hechos: mods-juegos. Especificos: minecraft-fabric, unity-mods.

## 1. Que motor y que version (no supongas: miralo)
- Archivos en la carpeta del juego: `*_Data/Managed/Assembly-CSharp.dll` = Unity Mono (C#, el mas facil);
  `GameAssembly.dll` + `il2cpp_data` = Unity IL2CPP (otro cargador, metodos generados); `*.pak` + `Engine/` = Unreal;
  `*.esm/*.esp` + `Data/` = Bethesda (Skyrim, Fallout); `*.pck` = Godot; `*.vpk` = Source.
- Version exacta del juego (la de Steam) y si ya existe una comunidad de modding con plantilla: usar SU plantilla y
  SU cargador. Lo que ya usan miles de mods es lo que funciona.

## 2. Herramienta segun el motor (verifica en la pagina oficial la version que corresponde)
- Unity Mono: BepInEx 5 + HarmonyX (parches a metodos sin tocar la DLL original). IL2CPP: BepInEx 6 o MelonLoader.
  Para ver el codigo del juego: ILSpy / dnSpyEx (leer, no redistribuir).
- Unreal: UE4SS (scripts Lua y mods de Blueprints); pak de reemplazo para assets. Revisar la version de Unreal.
- Bethesda: plugins (.esp/.esl) con xEdit (SSEEdit) o el Creation Kit; scripts en Papyrus (compilador del Creation
  Kit); extensiones nativas con SKSE (Skyrim SE/AE: la version de SKSE tiene que calzar con la del juego).
  Spriggit convierte un plugin a texto (YAML/JSON): sirve para git, diffs y para que la IA lea y edite el contenido.
- Muchos juegos tienen datos en JSON/XML/CSV: si el cambio es de numeros (dano, precios, stats), hacerlo ahi primero.

## 3. Herramientas de Windows en este PC (Linux)
- Corren con Proton/Wine: lo mas simple es agregarlas a Steam como "juego no de Steam" y forzar el MISMO Proton y la
  misma carpeta compatdata del juego (asi ven sus archivos). O `protontricks <appid> ...` para correr dentro de su
  prefijo. Lo que necesite instalar en el sistema: klem-instalar (ver linux-sistema).
- Rutas del juego bajo Proton: ver mods-juegos (compatdata/<appid>/pfx/drive_c/...).

## 4. Reglas que evitan perder partidas y horas
- NUNCA editar los archivos originales del juego: el mod va aparte (carpeta de mods, plugin propio, parche Harmony).
  Si no hay otra forma, respaldo antes (`cp -a`), y anotarlo.
- Parchear lo minimo: un metodo con Harmony (Prefix/Postfix) mejor que reemplazar una clase; un registro sobrescrito
  en un plugin mejor que editar el maestro. Menos superficie = menos choques con otros mods y con updates.
- Compatibilidad: revisar choques con otros mods (en Bethesda, xEdit muestra conflictos; el orden de carga importa).
- Partidas guardadas: los scripts y datos que se guardan en la partida (Papyrus, Bethesda) no se sacan limpio de una
  partida: probar en una partida nueva o en una copia del guardado.
- Configurable: valores en un archivo de config (BepInEx ConfigEntry, MCM en Skyrim), no fijos en el codigo.
- Log propio con prefijo del mod; ante un error, leer primero el log del cargador (BepInEx/LogOutput.log,
  UE4SS.log, Papyrus.0.log si esta activado).
- Versionar con git desde el principio; en el README del mod: version del juego, dependencias y como instalar.

## 5. Probar
- Lo prueba el usuario dentro del juego. Darle una lista corta de que mirar ("en el menu X debe aparecer Y; si no,
  mandame el log Z"). Compilar y revisar el log de carga si se puede hacer sin abrir el juego.
- Distribuir: solo lo propio. No subir archivos del juego ni assets de otros sin permiso.
