"""Apoio comum dos testes: caminhos do repositório e contrato carregado uma vez."""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

CONTRATO = os.path.join(RAIZ, "contratos", "fornecedor-pedidos.json")
CAOS_RUIM = os.path.join(RAIZ, "caos", "dia-ruim.json")
CAOS_INSTAVEL = os.path.join(RAIZ, "caos", "instavel.json")
FIXTURE = os.path.join(RAIZ, "fixtures", "pedido-real-2026-12-19.json")

from api_mock_contrato import contrato as mod_contrato  # noqa: E402


def contrato():
    return mod_contrato.carregar(CONTRATO)


class RelogioFalso:
    """Conta a espera do robô em vez de gastá-la — teste não dorme."""

    def __init__(self):
        self.total = 0.0

    def __call__(self, segundos):
        self.total += segundos
