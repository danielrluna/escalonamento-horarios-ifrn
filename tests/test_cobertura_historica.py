from unittest import TestCase

from elegibilidade_historica import detalhe_semestres
from validar_historico import criticos


class CoberturaHistoricaTest(TestCase):
    def test_separa_ausencia_comprovada_e_lacuna(self):
        semestres = ["2023.1", "2023.2", "2024.1", "2024.2"]
        serie = [dict(semestre=s, atuacao=True) for s in semestres]
        detalhes = detalhe_semestres(serie, semestres, {}, set(), {}, {"2023.1": 7}, {"2024.1"}, {})
        self.assertEqual([s["situacao"] for s in detalhes],
                         ["sem_aulas", "dados_insuficientes", "dados_insuficientes", "dados_insuficientes"])
        self.assertEqual([s["carga_conhecida"] for s in detalhes], [0, None, None, None])
        self.assertEqual(detalhes[0]["captura_sem_aulas"], 7)
        self.assertTrue(all(s["criticos_total"] is None for s in detalhes))

    def test_zero_critico_requer_apuracao(self):
        categorias = dict(chegada_antecipada=0, saida_tardia=0, saida_noturna=0)
        serie = [
            dict(semestre="2023.1", atuacao=True, esquema="segunda-quarta", carga_validada=10, criticos=categorias),
            dict(semestre="2023.2", atuacao=True, esquema="indefinido", status_esquema="candidato", carga_validada=12),
        ]
        detalhes = detalhe_semestres(serie, ["2023.1", "2023.2"], {"2023.1": 10, "2023.2": 12},
                                     {"2023.1", "2023.2"}, {"2023.1": serie[0]}, {}, set(), {})
        self.assertEqual([s["carga_conhecida"] for s in detalhes], [10, 12])
        self.assertEqual([s["carga_apurada"] for s in detalhes], [10, None])
        self.assertEqual([s["criticos_total"] for s in detalhes], [0, None])
        self.assertIn("candidato", detalhes[1]["motivo"])

    def test_criticos_com_preferencia_original_desconhecida(self):
        aulas = [
            {"categoria_critica": "chegada_antecipada", "classificacao": "preferencial"},
            {"categoria_critica": "saida_tardia", "classificacao": "não preferencial"},
            {"categoria_critica": None, "classificacao": "preferencial"},
        ]
        self.assertEqual(criticos(aulas, "segunda-quarta"),
                         dict(total=2, origem_desconhecida=2, chegada_antecipada=1, saida_tardia=1, saida_noturna=0))
