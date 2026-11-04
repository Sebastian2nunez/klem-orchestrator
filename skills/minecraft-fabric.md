# Mods de Minecraft con Fabric (1.21.x)

- Estructura: `src/main/java/...` (codigo), `src/main/resources/fabric.mod.json` (metadatos y entrypoints),
  `src/main/resources/assets/<modid>/` (texturas, lang, modelos), `*.mixins.json` si hay mixins.
- Compilar: `./gradlew build` (el jar sale en build/libs). La primera vez tarda (descarga dependencias).
  Errores de compilacion: busca "error:" en la salida y ve al archivo:linea.
- Versiones: minecraft_version, yarn_mappings, loader_version y fabric_version estan en gradle.properties; no las
  cambies sin que el usuario lo pida.
- Nombres de clases/metodos dependen de los mappings (Yarn). Si no estas seguro de un nombre, buscalo en el codigo
  existente del mod o en la documentacion de Fabric (https://docs.fabricmc.net) antes de usarlo.
- Lado cliente vs servidor: cosas de render/pantallas solo en el entrypoint "client". La logica del mundo corre en
  el servidor; no accedas a clases de cliente desde codigo comun.
- Probar dentro del juego lo hace el usuario (`runClient` abre el juego y no termina: no lo ejecutes tu).
