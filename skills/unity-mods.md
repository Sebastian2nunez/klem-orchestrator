# Mods de juegos Unity (ej. Blade & Sorcery)

- Suelen ser una DLL de C# (.NET Framework o netstandard, segun el juego) + archivos JSON/assets. Revisa un mod de
  ejemplo o la plantilla oficial del juego antes de crear la estructura: los formatos cambian entre versiones.
- Compilar: `dotnet build -c Release` si hay .csproj. Las referencias a las DLL del juego (Assembly-CSharp, UnityEngine.*)
  deben apuntar a la carpeta Managed del juego instalado; si faltan, pidele la ruta al usuario.
- Blade & Sorcery: los mods van en la carpeta Mods del juego (StreamingAssets\Mods) con su manifest; la API del juego
  es ThunderRoad. No inventes clases ni campos: confirma nombres en la wiki/documentacion de modding o en mods abiertos.
- Muchos cambios se hacen solo con JSON (stats de items, criaturas) sin codigo: prefierelo cuando alcance.
- Probar en el juego (y en VR) lo hace el usuario.
