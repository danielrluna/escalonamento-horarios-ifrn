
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

mkdir -p experiments/private
SAIDA=$(mktemp -d "experiments/private/reproducao_${MODULO_ARQUIVO}.XXXXXX")
DISCIPLINAS="$SAIDA/disciplinas_${MODULO_ARQUIVO}_lote.csv"
BLOCOS="$SAIDA/blocos_${MODULO_ARQUIVO}_lote.csv"
ENCAIXES="$SAIDA/encaixes_${MODULO_ARQUIVO}.csv"
DISPONIBILIDADE="$SAIDA/encaixes_${MODULO_ARQUIVO}_com_disponibilidade.csv"
PROPOSTA="$SAIDA/proposta_grade_${MODULO_ARQUIVO}.csv"
HTML="$SAIDA/grade_semanal.html"

echo "Saídas da rodada: $SAIDA"

# ==========================================
# Etapa 1 - Normalização das disciplinas
# ==========================================

echo "[1/8] Normalizando disciplinas..."

python3 normalizar_disciplinas.py \
    --modulo "$MODULO" \
    --secao-vazia \
    --saida "$DISCIPLINAS"

# ==========================================
# Etapa 2 - Geração dos blocos
# ==========================================

echo "[2/8] Gerando blocos de aulas..."

python3 normalizar_disciplinas.py \
    --blocos \
    --modulo "$MODULO" \
    --secao-vazia \
    --saida "$BLOCOS"

# ==========================================
# Etapa 3 - Geração dos encaixes
# ==========================================

echo "[3/8] Gerando encaixes..."

python3 gerar_encaixes.py "$BLOCOS" \
    --saida "$ENCAIXES"

# ==========================================
# Etapa 4 - Disponibilidade
# ==========================================

echo "[4/8] Cruzando disponibilidade..."

python3 cruzar_disponibilidade.py "$ENCAIXES" \
    --saida "$DISPONIBILIDADE"

# ==========================================
# Etapa 5 - Escalonamento
# ==========================================

echo "[5/8] Executando escalonador CP-SAT..."

python3 escalonar.py "$DISPONIBILIDADE" \
    --tempo "$TEMPO" \
    --saida "$PROPOSTA"

# ==========================================
# Etapa 6 - Visualização
# ==========================================

echo "[6/8] Gerando página HTML..."

python3 visualizar_grade.py "$PROPOSTA" \
    --saida "$HTML"

echo "[7/8] Avaliando a grade semanal..."
python3 avaliar_grade.py "$PROPOSTA" --saida "$SAIDA"

echo "[8/8] Gerando dashboard de métricas..."
python3 visualizar_metricas.py "$SAIDA"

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
echo "Métricas e dashboard: $SAIDA"
echo "=========================================="

