
#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "$0")"

# ==========================================
# Configuração do experimento
# ==========================================

MODULO="${1:-2027.1}"
MODULO_ARQUIVO="${MODULO//./_}"
TEMPO="${TEMPO:-60}"

INICIO=$(date +%s)

DISCIPLINAS="disciplinas_${MODULO_ARQUIVO}_lote.csv"
BLOCOS="blocos_${MODULO_ARQUIVO}_lote.csv"
ENCAIXES="encaixes_${MODULO_ARQUIVO}.csv"
DISPONIBILIDADE="encaixes_${MODULO_ARQUIVO}_com_disponibilidade.csv"
PROPOSTA="proposta_grade_${MODULO_ARQUIVO}.csv"
HTML="grade_semanal.html"

# ==========================================
# Verificação do ambiente
# ==========================================

if [ ! -f ".venv/bin/activate" ]; then
    echo "ERRO: Ambiente virtual não encontrado."
    echo "Execute os seguintes comandos:"
    echo "  python3 -m venv .venv"
    echo "  source .venv/bin/activate"
    echo "  python -m pip install -r requirements.txt"
    exit 1
fi

source .venv/bin/activate
if [ ! -f capturas_sadhi.sqlite ]; then
    echo "ERRO: Banco de dados não encontrado."
    exit 1
fi

echo "=========================================="
echo " ESCALONAMENTO DE HORÁRIOS DOCENTES"
echo " Módulo: $MODULO"
echo "=========================================="

# ==========================================
# Limpeza dos arquivos de saída anteriores
# ==========================================

echo "Removendo arquivos de saída anteriores..."

rm -f -- \
    "$DISCIPLINAS" \
    "$BLOCOS" \
    "$ENCAIXES" \
    "$DISPONIBILIDADE" \
    "$PROPOSTA" \
    "$HTML"

echo "Limpeza concluída."


# ==========================================
# Etapa 1 - Normalização das disciplinas
# ==========================================

echo "[1/6] Normalizando disciplinas..."

python3 normalizar_disciplinas.py \
    --modulo "$MODULO" \
    --secao-vazia \
    --saida "$DISCIPLINAS"

# ==========================================
# Etapa 2 - Geração dos blocos
# ==========================================

echo "[2/6] Gerando blocos de aulas..."

python3 normalizar_disciplinas.py \
    --blocos \
    --modulo "$MODULO" \
    --secao-vazia \
    --saida "$BLOCOS"

# ==========================================
# Etapa 3 - Geração dos encaixes
# ==========================================

echo "[3/6] Gerando encaixes..."

python3 gerar_encaixes.py "$BLOCOS" \
    --saida "$ENCAIXES"

# ==========================================
# Etapa 4 - Disponibilidade
# ==========================================

echo "[4/6] Cruzando disponibilidade..."

python3 cruzar_disponibilidade.py "$ENCAIXES" \
    --saida "$DISPONIBILIDADE"

# ==========================================
# Etapa 5 - Escalonamento
# ==========================================

echo "[5/6] Executando escalonador CP-SAT..."

python3 escalonar.py "$DISPONIBILIDADE" \
    --tempo "$TEMPO" \
    --saida "$PROPOSTA"

# ==========================================
# Etapa 6 - Visualização
# ==========================================

echo "[6/6] Gerando página HTML..."

python3 visualizar_grade.py "$PROPOSTA" \
    --saida "$HTML"

# ==========================================
# Resumo
# ==========================================

FIM=$(date +%s)

echo ""
echo "=========================================="
echo " EXPERIMENTO CONCLUÍDO"
echo "=========================================="
echo "Módulo: $MODULO"
echo "Tempo total: $((FIM - INICIO)) segundos"
echo "CSV: $PROPOSTA"
echo "HTML: $HTML"
echo "=========================================="

