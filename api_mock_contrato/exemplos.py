"""Geração determinística de exemplos a partir do schema.

Regras:

* a semente é fixa e o valor de um campo depende do CAMINHO dele, não da ordem em que o
  gerador passou pelos campos — acrescentar um campo no meio do contrato não muda os
  outros valores, e o diff do vídeo/teste continua legível;
* o que sai daqui é sempre validado contra o schema que o gerou (há teste provando).
"""
from __future__ import annotations

import random

from .esquema import resolver

_TEXTOS = ["alfa", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
_EXEMPLO_FORMATO = {
    "data-hora": "2026-12-22T09:30:00Z",
    "data": "2026-12-22",
    "email": "contato@fornecedor.example",
}


def _rng(semente: int, caminho: str) -> random.Random:
    return random.Random(f"{semente}|{caminho}")


def gerar(schema: dict, componentes: dict, semente: int = 20261222,
          caminho: str = "corpo"):
    """Devolve um valor de exemplo que obedece ao schema."""
    schema = resolver(schema, componentes)
    if "exemplo" in schema:
        return schema["exemplo"]
    rng = _rng(semente, caminho)
    if "enum" in schema:
        return schema["enum"][0]

    tipo = schema["tipo"]
    if tipo == "objeto":
        saida = {}
        props = schema.get("propriedades", {})
        obrigatorios = set(schema.get("obrigatorios", []))
        for nome, sub in props.items():
            if nome in obrigatorios:
                saida[nome] = gerar(sub, componentes, semente, f"{caminho}.{nome}")
        return saida
    if tipo == "lista":
        minimo = max(1, schema.get("min_itens", 1))
        quantos = min(minimo, schema.get("max_itens", minimo))
        return [gerar(schema["itens"], componentes, semente, f"{caminho}[{i}]")
                for i in range(quantos)]
    if tipo == "booleano":
        return True
    if tipo == "inteiro":
        piso = schema.get("minimo", 1)
        teto = schema.get("maximo", piso + 9)
        return rng.randint(int(piso), int(max(piso, teto)))
    if tipo == "decimal":
        piso = float(schema.get("minimo", 1.0))
        teto = float(schema.get("maximo", piso + 100.0))
        return round(rng.uniform(piso, teto), 2)
    # texto
    if "formato" in schema:
        return _EXEMPLO_FORMATO[schema["formato"]]
    base = rng.choice(_TEXTOS)
    if "min_tam" in schema and len(base) < schema["min_tam"]:
        base = base * (schema["min_tam"] // len(base) + 1)
    if "max_tam" in schema:
        base = base[: schema["max_tam"]]
    return base
