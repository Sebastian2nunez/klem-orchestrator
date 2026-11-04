# Git

- Mirar antes de hacer: `git status`, `git diff` (cambios sin guardar), `git log --oneline -15` (corren sin confirmacion).
- Guardar un paso que funciona: `git add -A; git commit -m "que se hizo"`. Commits chicos, uno por paso verificado.
- Probar algo arriesgado: `git switch -c prueba-nombre` y si sale bien se junta; si sale mal, se vuelve a la rama anterior.
- Nunca: `git reset --hard`, `git clean`, `git push --force` (la herramienta los bloquea o el usuario debe aprobarlos).
- Si el proyecto no tiene git, sugierele al usuario `git init` y un primer commit antes de cambios grandes.
