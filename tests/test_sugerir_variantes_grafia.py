"""scripts/sugerir_variantes_grafia.py — só propõe; não decide nem grava."""
import importlib.util
from collections import Counter
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sugerir_variantes_grafia.py"
_spec = importlib.util.spec_from_file_location("sugerir_variantes_grafia", _SCRIPT)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

TERMOS = {"ACALABRUTINIBE", "SOMATROPINA", "CURTA"}


def test_a_uma_letra():
    assert S.a_uma_letra("ACALUBRUTINIBE", "ACALABRUTINIBE")      # troca
    assert S.a_uma_letra("DAPAGLIFOZINA", "DAPAGLIFLOZINA")        # falta uma letra
    assert S.a_uma_letra("CIPROFLOXACINA", "CIPROFLOXACINO")
    assert not S.a_uma_letra("ACALABRUTINIBE", "ACALABRUTINIBE")   # igual
    assert not S.a_uma_letra("ACALABRUTINIBE", "ACALABRUTINIBXX")  # duas letras


def test_candidatos_propoe_mas_nao_decide():
    vocab = Counter({"ACALUBRUTINIBE": 3, "HOMATROPINA": 5, "ACALABRUTINIBE": 99, "CURTAS": 9, "MEDICAMENTOS": 800})
    c = S.candidatos(vocab, TERMOS)
    palavras = [p for _n, p, _a in c]
    assert palavras == ["HOMATROPINA", "ACALUBRUTINIBE"]            # mais frequente primeiro
    assert dict((p, a) for _n, p, a in c)["HOMATROPINA"] == ["SOMATROPINA"]   # É proposta: o humano rejeita
    # termo do catálogo, palavra curta (<10) e palavra distante não são propostos


def test_o_que_ja_esta_na_tabela_nao_e_proposto_de_novo():
    vocab = Counter({"ACALUBRUTINIBE": 3, "HOMATROPINA": 5})
    assert [p for _n, p, _a in S.candidatos(vocab, TERMOS, ja_tratadas={"ACALUBRUTINIBE"})] == ["HOMATROPINA"]
