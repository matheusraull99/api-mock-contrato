"""Detector de deriva: o fornecedor mudou e não avisou.

Entra uma resposta REAL gravada (fixture) e o componente do contrato que ela deveria
respeitar. Sai uma lista de derivas com o caminho do campo e — quando dá para inferir —
o palpite de renomeação, que é a mudança mais comum e a mais chata de descobrir:
``prazo_entrega`` virou ``prazoEntrega`` e o robô passou a gravar prazo vazio sem erro
nenhum no log.

Classificação: ``campo_ausente``, ``campo_novo``, ``renomeado``, ``tipo_mudou``,
``enum_novo``, ``formato_mudou``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .esquema import resolver, tipo_de


@dataclass(frozen=True)
class Deriva:
    """Uma mudança do fornecedor em relação ao contrato."""

    caminho: str
    tipo: str
    detalhe: str
    quebra: bool

    def __str__(self) -> str:
        marca = "QUEBRA" if self.quebra else "aviso "
        return f"[{marca}] {self.caminho} — {self.tipo}: {self.detalhe}"


def _normalizar(nome: str) -> str:
    return nome.replace("_", "").replace("-", "").lower()


def detectar(contrato, componente: str, amostra, caminho: str = "resposta") -> list:
    """Compara uma amostra real com o schema do componente declarado."""
    schema = resolver({"$ref": componente}, contrato.componentes)
    return _comparar(schema, amostra, contrato.componentes, caminho)


def detectar_em_arquivo(contrato, componente: str, caminho_fixture: str) -> list:
    with open(caminho_fixture, encoding="utf-8") as f:
        return detectar(contrato, componente, json.load(f))


def _comparar(schema, valor, componentes, caminho) -> list:
    schema = resolver(schema, componentes)
    saida = []
    esperado = schema["tipo"]
    obtido = tipo_de(valor)
    if obtido == "inteiro" and esperado == "decimal":
        obtido = "decimal"
    if valor is None:
        if not schema.get("nulo_permitido", False):
            saida.append(Deriva(caminho, "tipo_mudou", "passou a vir nulo", True))
        return saida
    if obtido != esperado:
        saida.append(Deriva(caminho, "tipo_mudou",
                            f"contrato diz {esperado}, veio {obtido}", True))
        return saida

    if esperado == "objeto":
        saida.extend(_comparar_objeto(schema, valor, componentes, caminho))
    elif esperado == "lista":
        itens = schema.get("itens")
        for i, item in enumerate(valor[:3]):  # 3 itens bastam para achar deriva de forma
            saida.extend(_comparar(itens, item, componentes, f"{caminho}[{i}]"))
    elif esperado == "texto":
        if "enum" in schema and valor not in schema["enum"]:
            saida.append(Deriva(
                caminho, "enum_novo",
                f"{valor!r} fora do enum ({len(schema['enum'])} valores)", True))
        if "padrao" in schema:
            if not re.match(schema["padrao"], valor):
                saida.append(Deriva(caminho, "formato_mudou",
                                    f"{valor!r} não casa com {schema['padrao']}", True))
    return saida


def _comparar_objeto(schema, valor, componentes, caminho) -> list:
    saida = []
    props = schema.get("propriedades", {})
    obrigatorios = set(schema.get("obrigatorios", []))
    ausentes = [n for n in props if n not in valor]
    novos = [n for n in valor if n not in props]

    mapa_novos = {_normalizar(n): n for n in novos}
    renomeados = {}
    for antigo in list(ausentes):
        chave = _normalizar(antigo)
        if chave in mapa_novos:
            novo = mapa_novos[chave]
            renomeados[antigo] = novo
            ausentes.remove(antigo)
            novos.remove(novo)
            saida.append(Deriva(
                f"{caminho}.{antigo}", "renomeado",
                f"virou {novo!r} (mesmo campo)", antigo in obrigatorios))

    for nome in ausentes:
        saida.append(Deriva(
            f"{caminho}.{nome}", "campo_ausente",
            "declarado no contrato, ausente na resposta real", nome in obrigatorios))
    for nome in novos:
        saida.append(Deriva(
            f"{caminho}.{nome}", "campo_novo",
            f"não está no contrato (veio {tipo_de(valor[nome])})", False))

    for nome, sub in props.items():
        real = nome if nome in valor else renomeados.get(nome)
        if real is not None and real in valor:
            saida.extend(_comparar(sub, valor[real], componentes, f"{caminho}.{nome}"))
    return saida


def resumo(derivas) -> dict:
    """Contagem por tipo + quantas quebram o robô (para o portão do pipeline)."""
    contagem = {}
    for d in derivas:
        contagem[d.tipo] = contagem.get(d.tipo, 0) + 1
    return {"total": len(derivas),
            "quebram": sum(1 for d in derivas if d.quebra),
            "por_tipo": contagem}
