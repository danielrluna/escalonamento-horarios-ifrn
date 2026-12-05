from collections import defaultdict
from unittest import TestCase
from unittest.mock import patch

from normalizar_grades_turmas import reconstruir_docentes
from validar_historico import DIAS_UTEIS, classificar_esquema, codigo_critico, inferir_esquema


class EsquemasSemanaisTest(TestCase):
    def test_inferencia_de_menor_bloco(self):
        casos = [
            (("segunda", "terça", "quarta"), ("segunda-quarta", "inferido", ["segunda-quarta"])),
            (("quarta", "quinta", "sexta"), ("quarta-sexta", "inferido", ["quarta-sexta"])),
            (("terça", "quarta", "quinta"), ("terca-quinta", "inferido", ["terca-quinta"])),
            (DIAS_UTEIS, ("segunda-sexta", "inferido", ["segunda-sexta"])),
            (("terça", "quinta"), ("terca-quinta", "inferido", ["terca-quinta"])),
            (("segunda", "quarta"), ("segunda-quarta", "inferido", ["segunda-quarta"])),
            (("quarta", "sexta"), ("quarta-sexta", "inferido", ["quarta-sexta"])),
            (("terça", "quarta"), ("indefinido", "candidato", ["segunda-quarta", "terca-quinta"])),
            (("quarta", "quinta"), ("indefinido", "candidato", ["quarta-sexta", "terca-quinta"])),
            (("quarta",), ("indefinido", "indefinido", [])),
            (("segunda", "sexta"), ("indefinido", "candidato", ["segunda-sexta"])),
            (("segunda", "terça", "quinta", "sexta"), ("indefinido", "candidato", ["segunda-sexta"])),
            (("sábado",), ("indefinido", "indefinido", [])),
            ((), ("indefinido", "indefinido", [])),
        ]
        for dias, esperado in casos:
            with self.subTest(dias=dias):
                self.assertEqual(inferir_esquema(dias), esperado)

    def test_posicoes_criticas_por_bloco(self):
        casos = [
            ("segunda-quarta", "segunda", "quarta"), ("quarta-sexta", "quarta", "sexta"),
            ("terca-quinta", "terça", "quinta"), ("segunda-sexta", "segunda", "sexta"),
        ]
        for esquema, inicio, fim in casos:
            esperadas = {(inicio, f"M{i}"): "chegada_antecipada" for i in range(1, 5)}
            esperadas.update({(fim, f"V{i}"): "saida_tardia" for i in range(5, 7)})
            esperadas.update({(fim, f"N{i}"): "saida_noturna" for i in range(1, 5)})
            for dia in DIAS_UTEIS:
                for turno, maximo in [("M", 6), ("V", 6), ("N", 4)]:
                    for i in range(1, maximo + 1):
                        posicao = f"{turno}{i}"
                        with self.subTest(esquema=esquema, dia=dia, posicao=posicao):
                            self.assertEqual(codigo_critico({"dia": dia, "posicao": posicao}, esquema),
                                             esperadas.get((dia, posicao)))

    def test_confirmacao_anterior_prevalece(self):
        self.assertEqual(classificar_esquema(["segunda", "quarta"], "segunda-sexta"),
                         ("segunda-sexta", "confirmado", []))
        self.assertEqual(classificar_esquema(["terça"], "quarta-sexta"),
                         ("quarta-sexta", "conflitante", []))
        for esquema in ("outro", "indefinido"):
            self.assertIsNone(codigo_critico({"dia": "segunda", "posicao": "M1"}, esquema))

    @patch("normalizar_grades_turmas.legado_por_nome", return_value=(defaultdict(set), defaultdict(set)))
    def test_aulas_ocupadas_compartilhadas_e_resultado_nao_apuravel(self, _legado):
        base = dict(semestre="2026.1", docente="Docente de teste", dia="terça", inicio="07:00", fim="07:45",
                    id_cadastro="teste", id_docente=None, generico=False, posicao="M1",
                    disciplina="Disciplina de teste", id_aula_compartilhada="aula-1")
        aulas = [
            dict(base, turma="A"), dict(base, turma="B"),
            dict(base, turma="A", dia="quinta", posicao="V5", inicio="16:00", fim="16:45"),
            dict(base, turma="A", dia="quinta", posicao="N1", inicio="19:00", fim="19:45"),
        ]
        grades, _ = reconstruir_docentes(aulas, None, ["2026.1"], {})
        self.assertEqual(grades[0]["horas_aula"], 3)
        self.assertEqual(grades[0]["esquema"], "terca-quinta")
        self.assertEqual(grades[0]["criticos"], dict(chegada_antecipada=1, saida_tardia=1, saida_noturna=1))
        for esquema in ("outro", "indefinido"):
            grades, _ = reconstruir_docentes(aulas, None, ["2026.1"], {("teste", "2026.1"): esquema})
            self.assertIsNone(grades[0]["criticos"])
            self.assertTrue(all(a["categoria_critica"] is None for a in aulas))
