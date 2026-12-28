"""Cuenta, con las cifras de un archivo concreto, cómo se llegó a cada conclusión sobre él.

No mide nada: enseña los pasos que el análisis dejó guardados. Primero va el cuadro, para decidir
de un vistazo; después, los apartados que lo explican, cada uno con un resultado, las líneas que
lo justifican y, si hace falta, una tabla.

Una cifra del cuadro que reaparece en un apartado lleva el mismo color.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from statistics import median

from tamiz import calidad, grupos, relevo
from tamiz.almacen import Almacen, Ficha
from tamiz.calidad import EFICIENCIA_CODEC, Medicion, Nota
from tamiz.comparativa import (
    FPS_DISTINTOS,
    FPS_EQUIVALENTES,
    VENTAJA_CLARA,
    bitrate_de,
    texto_bitrate,
    texto_mp,
    texto_pct,
)
from tamiz.configuracion import Configuracion
from tamiz.decision import CONSERVAR
from tamiz.errores import ErrorOperacion
from tamiz.grupos import Grupo
from tamiz.medios import VIDEO

RESPALDOS = 3
BITS_DE_HUELLA = 64
CUADRO = (
    "nota", "resolucion", "detalle", "efectivos", "fps", "bitrate", "duracion", "limpieza", "encuadre",
)
"""El orden del cuadro: antes lo que más pesa al decidir."""
ANCHO_VISIBLE = 2.56
"""Píxeles que ocupa un borde, del 10 al 90 % de su altura, por cada uno de desviación."""
_TINTE = re.compile("\x02(\\w+)\x1f(.*?)\x03", re.DOTALL)

Cifras = Mapping[str, dict]
"""Las de un archivo, por clave. Falta la que no se le midió."""


@dataclass
class Apartado:
    titulo: str
    resultado: str
    lineas: list[str] = field(default_factory=list)
    tabla: list[list[str]] = field(default_factory=list)


def explicar(almacen: Almacen, archivo: int, ajustes: Configuracion) -> dict:
    grupo, ficha = next(
        ((g, f) for g in grupos.todos(almacen).values() for f in g.fichas if f.archivo.id == archivo),
        (None, None),
    )
    if grupo is None or ficha is None:
        raise ErrorOperacion("El archivo no está en ningún grupo.")
    marcados = {f.archivo.id for f in grupo.fichas if f.descartado}
    relevo.sin_contar(almacen, grupo, marcados, ajustes.decision)
    es_video = ficha.archivo.tipo == VIDEO
    del_grupo = {p["id"]: {c["clave"]: c for c in p["cifras"]} for p in grupos.trazar(almacen, grupo)}
    cifras = del_grupo[archivo]
    if not grupo.compite:
        return _sin_comparar(almacen, grupo, ficha, cifras)
    apartados = [_sugerencia(almacen, grupo, ficha, ajustes, del_grupo)]
    if ficha.medicion.pixeles:
        apartados += [
            _nota(grupo, ficha, ajustes, cifras), _detalle(almacen, ficha, cifras),
            _resolucion(grupo, ficha, del_grupo),
        ]
        if es_video:
            apartados += [_fotogramas(ficha, cifras), _bitrate(ficha, cifras)]
        apartados.append(_limpieza(ficha, ajustes, cifras))
        if es_video:
            apartados.append(_duracion(ficha, cifras))
    return {
        "id": archivo, "ruta": ficha.archivo.ruta, "sugerido": ficha.conviene, "frente": _frente(grupo),
        "avisos": _avisos(grupo, ficha), "cuadro": [cifras[c] for c in CUADRO if c in cifras],
        "apartados": _presentar(apartados),
    }


def _sin_comparar(almacen: Almacen, grupo: Grupo, ficha: Ficha, cifras: Cifras) -> dict:
    """Lo que se midió del archivo por sí solo, sin nota ni sugerencia."""
    avisos = ["Está en Compilados: lo que cuenta es qué partes suyas están en otros archivos."
              if grupo.de_compilados else "En este grupo no se compara nada: son sus propias medidas."]
    apartados = []
    if ficha.medicion.pixeles:
        apartados = [_detalle(almacen, ficha, cifras)]
        if ficha.archivo.tipo == VIDEO:
            apartados += [_fotogramas(ficha, cifras), _bitrate(ficha, cifras)]
    else:
        avisos += _avisos(grupo, ficha)
    return {
        "id": ficha.archivo.id, "ruta": ficha.archivo.ruta, "sugerido": None, "avisos": avisos,
        "cuadro": [cifras[c] for c in CUADRO if c in cifras and c != "nota"],
        "apartados": _presentar(apartados),
    }


def _frente(grupo: Grupo) -> str:
    """Con quién se compara: lo marcado para descartar queda fuera."""
    quedan = sum(not f.descartado for f in grupo.fichas)
    if quedan == len(grupo.fichas) or grupo.desactualizado:
        return "Frente al grupo"
    return f"Frente a {'los' if quedan != 1 else 'el'} {quedan} sin marcar"


def _presentar(apartados: list[Apartado]) -> list[dict]:
    return [
        {
            "titulo": a.titulo, "resultado": _trocear(a.resultado),
            "lineas": [_trocear(x) for x in a.lineas],
            "tabla": [[_trocear(x) for x in fila] for fila in a.tabla],
        }
        for a in apartados
    ]


def _tinte(texto: str, cifras: Cifras, clave: str) -> str:
    """El texto con el color que tiene esa cifra en el cuadro."""
    marca = cifras.get(clave, {}).get("marca")
    return f"\x02{marca}\x1f{texto}\x03" if marca else texto


def _tinte_si_es(texto: str, cifras: Cifras, clave: str) -> str:
    """Solo si es la misma cifra: un paso intermedio puede coincidir con ella o no."""
    return _tinte(texto, cifras, clave) if texto == cifras.get(clave, {}).get("texto") else texto


def _trocear(texto: str) -> list[list[str | None]]:
    """Trozos de texto con su color, o None."""
    partes = _TINTE.split(texto)
    trozos: list[list[str | None]] = [[partes[0], None]]
    for marca, tenido, liso in zip(partes[1::3], partes[2::3], partes[3::3], strict=True):
        trozos += [[tenido, marca], [liso, None]]
    return [t for t in trozos if t[0]]


def _avisos(grupo: Grupo, ficha: Ficha) -> list[str]:
    avisos = []
    if ficha.descartado:
        avisos.append("Lo has marcado para descartar, así que no entra en la comparación. Desmárcalo "
                      "para sumarlo.")
    if not ficha.medicion.pixeles:
        avisos.append("Solo se miden los archivos que tienen copias, y este no las tenía al analizar.")
    elif ficha.medicion.prueba is None:
        avisos.append("Se analizó con una versión anterior, que no guardaba todos los pasos. "
                      "Vuelve a ejecutar «tamiz analizar» para verlos.")
    if grupo.desactualizado:
        avisos.append("El grupo está desactualizado: lo que depende de los demás archivos es de antes "
                      "del último cambio. Se rehace con «Cifras y pistas», en el circuito (↻).")
    return avisos


def _fino(x: float) -> str:
    return f"{100 * x:.1f} %"


def _medidas(ficha: Ficha) -> str:
    return f"{ficha.archivo.metadatos.ancho}×{ficha.archivo.metadatos.alto}"


def _equivalente(ficha: Ficha) -> str:
    m = ficha.archivo.metadatos
    lado = (ficha.medicion.pixeles_efectivos / max(1, m.ancho * m.alto)) ** 0.5
    return f"{m.ancho * lado:.0f}×{m.alto * lado:.0f}"


def _zona_util(ficha: Ficha) -> float:
    m, propia = ficha.archivo.metadatos, ficha.medicion
    # Los análisis anteriores no la guardaban, pero va incluida en los píxeles.
    return propia.util if propia.util is not None else min(1.0, propia.pixeles / (m.ancho * m.alto))


def _conclusion(cifras: Cifras, clave: str) -> list[str]:
    """La misma nota que se lee al pasar el ratón por la cifra."""
    if clave not in cifras or not cifras[clave]["rango"]:
        return []  # No hay con qué compararla.
    if not cifras[clave]["marca"]:
        return ["No destaca: ni es la mayor ni la menor de las que se comparan, o todas son iguales."]
    nota = cifras[clave]["nota"].replace("engaña: ", "engaña, porque ")
    return [f"{_tinte('Conclusión:', cifras, clave)} {nota}."]


def _sugerencia(
    almacen: Almacen, grupo: Grupo, ficha: Ficha, ajustes: Configuracion, del_grupo: Mapping[int, Cifras]
) -> Apartado:
    limites, m = ajustes.decision, ficha.medicion
    cifras = del_grupo[ficha.archivo.id]
    lineas = [f"Motivo: {ficha.razon}."]
    if any(f.descartado for f in grupo.fichas) and not grupo.desactualizado:
        lineas.append("Lo que has marcado para descartar no cuenta: ni compite ni respalda a las demás.")
    if m.puesto:
        p = m.puesto
        lineas.append(
            "Las copias se ordenan por nota × √(contenido × encuadre), estos dos respecto a la que más "
            f"tiene: {_tinte_si_es(f'{p.nota:.2f}', cifras, 'nota')} × "
            f"√({p.completitud:.2f} × {p.amplitud:.2f}) = {p.valor:.2f}."
        )
        lineas.append(
            "La primera se conserva. Otra solo sobra si las ya conservadas cubren al menos el "
            f"{texto_pct(limites.cobertura_descarte)} de su contenido, muestran al menos el "
            f"{texto_pct(limites.encuadre_minimo)} de su encuadre y su nota no es más de "
            f"{limites.tolerancia_calidad:.2f} peor."
        )
    tabla = _respaldos(almacen, grupo, ficha, del_grupo)
    if tabla:
        lineas.append("Frente a las otras que se sugiere conservar:")
    return Apartado(
        "Sugerencia", "★ conservar" if ficha.conviene else "se puede descartar",
        lineas, tabla,
    )


def _respaldos(
    almacen: Almacen, grupo: Grupo, ficha: Ficha, del_grupo: Mapping[int, Cifras]
) -> list[list[str]]:
    propio = ficha.archivo.id
    # Las de su grupo ya tienen en cuenta lo marcado.
    todas = {f.archivo.id: f for f in (*almacen.fichas(), *grupo.fichas)}
    sugeridas = {
        n: f for n, f in todas.items()
        if f.sugerencia == CONSERVAR and f.presente and not f.descartado and n != propio
    }
    filas = []
    for r in almacen.relaciones(propio):
        otra = sugeridas.get(r.b if r.a == propio else r.a)
        if otra:
            filas.append((r.cobertura_a if r.a == propio else r.cobertura_b, r.distancia, otra))
    filas.sort(key=lambda x: (-x[0], x[1]))
    encuadre = max(ficha.medicion.encuadre, 0.05)
    tabla = [
        [f.archivo.ruta, texto_pct(cubre), texto_pct(f.medicion.encuadre / encuadre),
         _tinte(f"{f.medicion.puntaje:.2f}", del_grupo.get(f.archivo.id, {}), "nota")
         if f.medicion.pixeles else "–",
         f"{distancia:.1f} de {BITS_DE_HUELLA}"]
        for cubre, distancia, f in filas[:RESPALDOS]
    ]
    return [["Copia", "Cubre", "Encuadre", "Nota", "Bits distintos"], *tabla] if tabla else []


def _desglose(grupo: Grupo, ficha: Ficha, ajustes: Configuracion) -> Nota | None:
    m = ficha.medicion
    if m.nota or grupo.desactualizado:
        return m.nota
    # Un análisis anterior no la guardaba: se rehace, y solo vale si da lo mismo.
    medidas: list[Medicion] = [f.medicion for f in grupo.fichas if f.medicion.pixeles]
    nota = calidad.desglosar(medidas, ajustes.calidad)[next(i for i, x in enumerate(medidas) if x is m)]
    return nota if abs(nota.total - _penalizacion(m) - m.puntaje) < 0.005 else None


def _penalizacion(m: Medicion) -> float:
    return calidad.PENALIZACION_ALTERADA * m.alterada


def _nota(grupo: Grupo, ficha: Ficha, ajustes: Configuracion, cifras: Cifras) -> Apartado:
    m = ficha.medicion
    apartado = Apartado("Nota", f"{_tinte(f'{m.puntaje:.2f}', cifras, 'nota')} de 1")
    n = _desglose(grupo, ficha, ajustes)
    if n is None:
        apartado.lineas.append("No quedó guardado con qué copias se comparó.")
        return apartado
    nominal = calidad.PESO_NOMINAL
    densidad = _tinte_si_es(texto_mp(n.densidad), cifras, "efectivos")
    limpieza = _tinte(f"{n.limpieza:.2f}", cifras, "limpieza")
    cuentas = [
        ("Detalle", f"{1 - nominal:.2f} × √({densidad} / {texto_mp(n.mejor_densidad)}) + "
                    f"{nominal:.2f} × √({texto_mp(n.nominal)} / {texto_mp(n.mejor_nominal)})",
         n.detalle),
        ("Limpieza", "lleva fondo de relleno" if m.relleno else "ver «Limpieza y encuadre»", n.limpieza),
        ("Fluidez", f"{m.fps:.1f} / {n.tope_fps:.1f} fps distintos, como mucho 1"
         if n.tope_fps else "no se aplica a imágenes", n.fluidez),
    ]
    apartado.lineas.append(
        "Suma ponderada de tres valores de 0 a 1. En el detalle, cada archivo se divide entre el "
        "mejor del grupo: primero en píxeles efectivos y luego en declarados."
    )
    if abs(m.encuadre - 1) >= 0.005:
        apartado.lineas.append(
            f"Esos píxeles van divididos entre la parte de la escena que muestra "
            f"({_tinte(texto_pct(m.encuadre), cifras, 'encuadre')}), "
            "para que un recorte no gane por ir ampliado."
        )
    apartado.tabla = [["Parte", "Cuenta", "Valor", "Porcentaje", "Suma"]] + [
        [parte, cuenta, limpieza if parte == "Limpieza" else f"{valor:.2f}", texto_pct(peso),
         f"{valor * peso:.3f}"]
        for (parte, cuenta, valor), peso in zip(cuentas, n.pesos, strict=True)
    ]
    if m.alterada:
        apartado.tabla.append(
            ["Alterada", "en espejo o con otro color que la mayoría", "", "", f"−{_penalizacion(m):.3f}"]
        )
    apartado.tabla.append(["Total", "", "", "", _tinte(f"{m.puntaje:.3f}", cifras, "nota")])
    apartado.lineas += _conclusion(cifras, "nota")
    return apartado


def _detalle(almacen: Almacen, ficha: Ficha, cifras: Cifras) -> Apartado:
    m = ficha.medicion
    detalle = _tinte(texto_pct(m.detalle), cifras, "detalle")
    medido = median(m.detalles) if m.detalles else m.detalle / m.ajuste
    sin_ajustar = _tinte_si_es(texto_pct(medido), cifras, "detalle")
    apartado = Apartado("Detalle real", f"{detalle} por lado", [
        "Se mira cuántos píxeles ocupan los bordes más marcados al pasar de un lado a otro: un 540p "
        "ampliado a 1080p declara el doble por lado, pero sus bordes ocupan el doble. Ni el grano ni "
        "los rótulos cuentan como detalle.",
    ])
    if m.prueba:
        medidas = ", ".join(map(texto_pct, m.detalles))
        apartado.lineas.append(
            f"Medido en {len(m.detalles)} fotogramas: {medidas}. Mediana: {sin_ajustar}."
            if len(m.detalles) > 1 else f"Medido en este archivo: {sin_ajustar}."
        )
        apartado.lineas.append(_bordes(m, cifras))
        if abs(m.ajuste - 1) >= 0.005:
            referencia = almacen.archivo(m.referencia) if m.referencia else None
            apartado.lineas.append(
                "Unas escenas tienen más detalle que otras. Se corrige con la referencia del grupo"
                f"{f' ({referencia.ruta})' if referencia else ''}, medida en las mismas: "
                f"{sin_ajustar} × {m.ajuste:.2f} = {detalle}"
                f"{', que es el máximo' if medido * m.ajuste > 1.005 else ''}."
            )
    util = _zona_util(ficha)
    contenido = m.pixeles / max(1.0, ficha.archivo.metadatos.ancho * ficha.archivo.metadatos.alto * util)
    apartado.lineas.append(
        f"Píxeles efectivos: {_tinte(_medidas(ficha), cifras, 'resolucion')} × ({detalle})²"
        + (f" × {util:.2f} sin bandas" if util < 0.995 else "")
        + (f" × {contenido:.2f} sin el fondo de relleno" if contenido < 0.995 else "")
        + f" = {_tinte(texto_mp(m.pixeles_efectivos), cifras, 'efectivos')}, "
        f"como un {_equivalente(ficha)} auténtico."
    )
    apartado.lineas += _conclusion(cifras, "detalle")
    return apartado


def _bordes(m: Medicion, cifras: Cifras) -> str:
    p = m.prueba
    if not p or p.borde is None:
        return "No tiene bordes marcados que medir: se da por bueno al 100 %."
    ocupan, nitido = (ANCHO_VISIBLE * max(x, calidad.BORDE_NITIDO) for x in (p.borde, 0.0))
    cual = "En el más cercano a la mediana" if len(m.detalles) > 1 else "En esa medida"
    return (f"{cual}, ocupan {ocupan:.1f} píxeles; sin ninguna pérdida serían {nitido:.1f}: "
            f"{nitido:.1f} / {ocupan:.1f} = {_tinte_si_es(texto_pct(p.escala), cifras, 'detalle')}.")


def _resolucion(grupo: Grupo, ficha: Ficha, del_grupo: Mapping[int, Cifras]) -> Apartado:
    m, meta, cifras = ficha.medicion, ficha.archivo.metadatos, del_grupo[ficha.archivo.id]
    declara = _tinte(texto_mp(meta.ancho * meta.alto), cifras, "resolucion")
    efectivos = _tinte(texto_mp(m.pixeles_efectivos), cifras, "efectivos")
    apartado = Apartado("Resolución", _tinte(_medidas(ficha), cifras, "resolucion"), [
        f"Declara {declara} y muestra {efectivos} efectivos.",
    ])
    otras = [f for f in grupo.fichas if f is not ficha and f.medicion.pixeles and not f.descartado]
    mejor = max(otras, key=lambda f: f.medicion.pixeles_efectivos, default=None)
    if mejor:
        suyas = del_grupo[mejor.archivo.id]
        veces = mejor.medicion.pixeles_efectivos / max(1.0, m.pixeles_efectivos)
        apartado.lineas.append(
            f"De las demás, la de más detalle es {mejor.archivo.ruta}: "
            f"{_tinte(_medidas(mejor), suyas, 'resolucion')} con "
            f"{_tinte(texto_mp(mejor.medicion.pixeles_efectivos), suyas, 'efectivos')} efectivos, "
            f"{veces:.2f} veces los de esta."
        )
    apartado.lineas.append(
        "Una resolución engaña si otra copia más pequeña tiene más de "
        f"{VENTAJA_CLARA} veces sus píxeles efectivos."
    )
    apartado.lineas += _conclusion(cifras, "resolucion")
    return apartado


def _fotogramas(ficha: Ficha, cifras: Cifras) -> Apartado:
    declarados, reales = ficha.archivo.metadatos.fps, ficha.medicion.fps
    parte = reales / declarados if declarados else 1.0
    distintos = _tinte(f"{reales:.1f}", cifras, "fps")
    return Apartado("Fotogramas", f"{distintos} distintos por segundo", [
        "En los 2.5 segundos centrales se quitan los fotogramas casi iguales al anterior y se cuentan "
        f"los que quedan: {distintos} por segundo de {_tinte(f'{declarados:.2f}', cifras, 'fps')} "
        f"declarados, el {_tinte(texto_pct(parte), cifras, 'fps')}.",
        f"Engaña si baja del {texto_pct(FPS_DISTINTOS)} y otra copia que declara menos fps muestra "
        f"al menos el {texto_pct(FPS_EQUIVALENTES)} de sus fotogramas distintos.",
        *_conclusion(cifras, "fps"),
    ])


def _bitrate(ficha: Ficha, cifras: Cifras) -> Apartado:
    codec, bitrate = ficha.archivo.metadatos.codec, bitrate_de(ficha)
    eficiencia = EFICIENCIA_CODEC.get(codec, 1.0)
    return Apartado("Bitrate", _tinte(texto_bitrate(bitrate), cifras, "bitrate"), [
        "Solo informa: no cuenta en la nota.",
        f"El códec {codec} cuenta ×{eficiencia:g} respecto a h264: "
        f"rinde como {texto_bitrate(bitrate * eficiencia)}.",
        f"Engaña si otra copia con menos bitrate tiene más de {VENTAJA_CLARA} veces su "
        "detalle real, o rinde esas veces más por usar un códec mejor.",
        *_conclusion(cifras, "bitrate"),
    ])


def _de_grano(m: Medicion, grano: float, parte: float) -> str:
    if m.ruido is None:
        return "Grano: no se ha podido comparar con el de otras copias."
    limites = (f"Por debajo de {calidad.GRANO_INVISIBLE:g} no se nota y desde {calidad.GRANO_MAXIMO:g} "
               "ya no puede empeorar")
    return (f"Grano: sus zonas lisas varían {grano:.1f} niveles de gris más que las de copias igual de "
            f"definidas. {limites}: resta el {_fino(parte)}.")


def _limpieza(ficha: Ficha, ajustes: Configuracion, cifras: Cifras) -> Apartado:
    m, tope = ficha.medicion, ajustes.calidad.superposicion_maxima
    bandas = 1 - _zona_util(ficha)
    rotulos = max(0.0, m.superposicion - calidad.PENALIZACION_BANDAS * bandas)
    grano = m.nota.grano if m.nota else 0.0
    por_grano = calidad.parte_de_grano(grano)
    limpieza = 0.0 if m.relleno else (1 - min(1.0, m.superposicion / tope)) * (1 - por_grano)
    limpia = _tinte(texto_pct(limpieza), cifras, "limpieza")
    encuadre = _tinte(texto_pct(m.encuadre), cifras, "encuadre")
    apartado = Apartado("Limpieza y encuadre", f"{limpia} y {encuadre}", [
        f"Rótulos o marcas que otras copias no llevan: {_fino(rotulos)} de la imagen.",
        f"Bandas alrededor: {_fino(bandas)} de la imagen, que cuenta la décima parte.",
        _de_grano(m, grano, por_grano),
    ])
    if m.relleno:
        apartado.lineas.append("Rellena el marco con un fondo borroso o fijo: "
                               f"la limpieza queda en el {limpia}.")
    else:
        apartado.lineas.append(
            f"(1 − {_fino(m.superposicion)} / {_fino(tope)}) × (1 − {_fino(por_grano)}) = {limpia}, "
            "con mínimo 0."
        )
    apartado.lineas.append(
        f"Muestra el {encuadre} de la escena que se ve en la referencia del grupo."
    )
    if m.alterada:
        apartado.lineas.append("Está en espejo o con otro color que la mayoría de las copias.")
    for clave in ("limpieza", "encuadre"):
        if cifras.get(clave, {}).get("marca"):
            apartado.lineas += _conclusion(cifras, clave)
    return apartado


def _duracion(ficha: Ficha, cifras: Cifras) -> Apartado:
    duracion = _tinte(f"{ficha.archivo.metadatos.duracion:.1f} s", cifras, "duracion")
    return Apartado("Duración", duracion, _conclusion(cifras, "duracion"))
