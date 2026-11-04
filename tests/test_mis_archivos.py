"""Archivos personales en solo lectura (parte 23) y el empujon cuando el modelo anuncia sin hacer (parte 14)."""
import io
import zipfile


def test_lee_un_zip_con_documentos_y_no_sale_de_las_carpetas(orq, tmp_path, monkeypatch):
    """28-10: "mi curriculum esta en Descargas, en un .zip": Klem no tenia como verlo y pedia que lo subiera."""
    (tmp_path / "Descargas").mkdir()
    (tmp_path / "secreto.txt").write_text("clave")
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:p><w:t>Experiencia en Python</w:t></w:p>"
                                        "<w:p><w:t>SQL &amp; Spark</w:t></w:p></w:document>")
    with zipfile.ZipFile(tmp_path / "Descargas" / "CV-123.zip", "w") as z:
        z.writestr("CV/Ana_Data.docx", docx.getvalue())
        z.writestr("CV/notas.txt", "Disponible desde enero")
    monkeypatch.setattr(orq["Path"], "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(orq["leer_config"].__globals__["Path"], "home", staticmethod(lambda: tmp_path))
    lista = orq["buscar_mis_archivos"]("cv")
    assert "Descargas/CV-123.zip" in lista
    otra = orq["buscar_mis_archivos"]("curriculum")         # se llama CV-...: igual lo muestra (lo mas reciente)
    assert "Ninguno se llama" in otra and "Descargas/CV-123.zip" in otra
    leido = orq["leer_mi_archivo"]("Descargas/CV-123.zip")
    assert "Experiencia en Python\nSQL & Spark" in leido and "Disponible desde enero" in leido
    assert "Disponible" not in orq["leer_mi_archivo"]("Descargas/CV-123.zip", "Ana_Data.docx")
    for fuera in ("secreto.txt", str(tmp_path / "secreto.txt"), "Descargas/../secreto.txt"):
        try:
            orq["leer_mi_archivo"](fuera)
            assert False, fuera
        except ValueError:
            pass


def test_anuncia_sin_hacer(orq):
    f = orq["anuncia_sin_hacer"]
    assert f("¡Bien! Ahora voy a acceder a tu archivo. Primero necesito listar los archivos para encontrar el .zip.")
    assert f("Entendido, leeré el archivo de tu CV y te doy la retroalimentación.")
    assert f("Stock demo funciona (365 pts, sin errores). Verifico el render de `/noticias` y luego una revision visual.")
    assert not f("Listo: la app funciona. Corre ./run.sh y abre http://localhost:8000.")
    assert not f("Tu CV esta bien armado: destaca SQL y Python.")
    assert not f("¿Voy a la carpeta Descargas o prefieres otra?")
    assert not f("")


def test_pista_de_skill_segun_el_tema(orq):
    """28-10: "revisa mi CV para Data Analyst" respondia sin abrir busqueda-de-empleo."""
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "Revisa mi CV para una oferta de Data Analyst con SQL"}]
    orq["pista_skills"](msgs, [])
    assert "busqueda-de-empleo, ciencia-de-datos" in msgs[-1]["content"] and "ver_skill" in msgs[-1]["content"]
    leida = [{"rol": "assistant", "extra": {"tool_calls": [{"function": {"name": "ver_skill",
                                                                          "arguments": '{"nombre": "busqueda-de-empleo"}'}}]}}]
    assert orq["skills_para"]("y la carta de presentacion para ese cv?", leida) == []      # ya la leyo en este chat
    assert orq["skills_para"]("hola, como estas", []) == []
