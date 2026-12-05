from unittest import TestCase

from elegibilidade_historica import preparar_catalogo


def cadastro(chave, nome, *, nomes=(), ids=(), **dados):
    return dict(id=chave, nome=nome, cadastrado=True, aparece=["2026.2"], aliases=[],
                origem_identidade=dict(nomes=nomes, ids=ids, aulas=1), **dados)


class IdentidadesDocentesTest(TestCase):
    def test_nome_exato_e_unico_exige_confirmacao(self):
        perfis = [cadastro("a", "Docente Histórico", nomes=["Docente Histórico"])]
        linhas, candidatos, _ = preparar_catalogo(perfis, {}, "2027.1", [], ["Docente Histórico"])
        self.assertEqual(linhas[0]["identidade_docente"]["situacao"], "candidata")
        self.assertEqual([r["id"] for r in candidatos], ["a"])
        linhas, _, _ = preparar_catalogo(perfis, {}, "2027.1", [], ["Docente Historico"])
        self.assertEqual(linhas[0]["identidade_docente"]["situacao"], "sem_correspondencia")

    def test_identificador_documentado_e_unico_confirma(self):
        perfis = [cadastro("a", "Docente Histórico", nomes=["Docente Histórico"], ids=["sadhi:42"])]
        linhas, candidatos, _ = preparar_catalogo(perfis, {}, "2027.1", [])
        self.assertEqual(linhas[0]["identidade_docente"]["situacao"], "confirmada")
        self.assertFalse(candidatos)
        linhas, _, _ = preparar_catalogo(perfis, {}, "2027.1", [("Docente Histórico", "sadhi:99", None)])
        self.assertEqual(linhas[0]["identidade_docente"]["situacao"], "conflito")

    def test_homonimos_e_ids_repetidos_exigem_revisao(self):
        homonimos = [cadastro("a", "Docente Histórico"), cadastro("b", "Docente Histórico")]
        repetido = [cadastro("a", "Primeiro Docente", id_sadhi="sadhi:42"),
                    cadastro("b", "Segundo Docente", id_sadhi="sadhi:42")]
        for perfis in [homonimos, repetido]:
            with self.subTest(perfis=perfis):
                linhas, candidatos, _ = preparar_catalogo(perfis, {}, "2027.1", [], ["Docente Histórico"])
                self.assertEqual([r["identidade_docente"]["situacao"] for r in linhas], ["conflito"] * 2)
                self.assertFalse(candidatos)

    def test_reaproveita_confirmacao_manual_sem_id(self):
        perfis = [cadastro("manual-a", "Docente Histórico", confirmacao_identidade={"fontes": ["Documento"]}),
                   cadastro("b", "EAD", classificacao="generico")]
        linhas, _, _ = preparar_catalogo(perfis, {}, "2027.1", [])
        por_id = {d["id"]: d["identidade_docente"] for d in linhas}
        self.assertEqual(por_id["manual-a"]["situacao"], "confirmada")
        self.assertTrue(por_id["manual-a"]["manual"])
        self.assertEqual(por_id["b"]["situacao"], "generico")

    def test_oferta_sozinha_nao_confirma_identidade(self):
        linhas, candidatos, _ = preparar_catalogo([], {"Docente Atual": 6}, "2027.1", [])
        self.assertEqual(linhas[0]["identidade_docente"]["situacao"], "sem_correspondencia")
        self.assertFalse(candidatos)
