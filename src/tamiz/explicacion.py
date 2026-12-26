"""Cuenta, con las cifras de un archivo concreto, cómo se llegó a cada conclusión sobre él.

No mide nada: enseña los pasos que el análisis dejó guardados. Cada apartado lleva un
resultado, las líneas que lo justifican y, si hace falta, una tabla.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from tamiz import calidad, grupos
from tamiz.almacen import Almacen, Ficha
from tamiz.calidad import BITS_POR_PIXEL_BUENO, EFICIENCIA_CODEC, Medicion, Nota
from tamiz.comparativa import FPS_DISTINTOS, FPS_EQUIVALENTES, VENTAJA_CLARA, inflada, texto_bitrate
from tamiz.configuracion import Configuracion
from tamiz.decision import CONSERVAR
from tamiz.errores import ErrorOperacion
from tamiz.grupos import Grupo
from tamiz.medios import VIDEO

RESPALDOS = 3
BITS_DE_HUELLA = 64
DURACION, RESOLUCION, FPS, BITRATE = range(4)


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
    es_video = ficha.archivo.tipo == VIDEO
    cifras = next((p["cifras"] for p in grupos.trazar(almacen, grupo) if p["id"] == archivo), None)
    apartados = [_sugerencia(almacen, grupo, ficha, ajustes)]
    if ficha.medicion.pixeles:
        apartados += [_nota(grupo, ficha, ajustes), _detalle(almacen, ficha)]
        apartados.append(_resolucion(grupo, ficha, cifras))
        if es_video:
            apartados.append(_fotogramas(ficha, cifras))
        apartados += [_compresion(ficha, cifras), _limpieza(ficha, ajustes)]
        if es_video:
            apartados.append(_duracion(ficha, cifras))
    return {
        "ruta": ficha.archivo.ruta, "sugerido": ficha.sugerencia == CONSERVAR,
        "avisos": _avisos(grupo, ficha), "apartados": [vars(a) for a in apartados],
    }


def _avisos(grupo: Grupo, ficha: Ficha) -> list[str]:
    avisos = []
    if not ficha.medicion.pixeles:
        avisos.append("Solo se miden los archivos que tienen copias, y este no las tenía al analizar.")
    elif ficha.medicion.prueba is None:
        avisos.append("Se analizó con una versión anterior, que no guardaba todos los pasos. "
                      "Vuelve a ejecutar «tamiz analizar» para verlos.")
    if grupo.desactualizado:
        avisos.append("El grupo está desactualizado: lo que depende de los demás archivos es de antes "
                      "del último cambio. Pulsa ↻ para rehacerlo.")
    return avisos


def _pct(x: float) -> str:
    return f"{100 * x:.0f} %"


def _fino(x: float) -> str:
    return f"{100 * x:.1f} %"


def _mp(pixeles: float) -> str:
    return f"{pixeles / 1e6:.2f} MP"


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


def _conclusion(cifras: Sequence[dict] | None, columna: int) -> list[str]:
    """La misma nota que se lee al pasar el ratón por la cifra."""
    if cifras is None:
        return []
    marca, nota = cifras[columna]["marca"], cifras[columna]["nota"]
    if not marca:
        return ["No destaca: ni es la mayor ni la menor del grupo, o todas son iguales."]
    return [_concluir(nota)]


def _concluir(nota: str) -> str:
    return f"Conclusión: {nota.replace('engaña: ', 'engaña, porque ')}."


def _sugerencia(almacen: Almacen, grupo: Grupo, ficha: Ficha, ajustes: Configuracion) -> Apartado:
    limites, m = ajustes.decision, ficha.medicion
    lineas = [f"Motivo: {ficha.motivo}."]
    if m.puesto:
        p = m.puesto
        lineas.append(
            "Las copias se ordenan por nota × √(contenido × encuadre), estos dos respecto a la que más "
            f"tiene: {p.nota:.2f} × √({p.completitud:.2f} × {p.amplitud:.2f}) = {p.valor:.2f}."
        )
        lineas.append(
            "La primera se conserva. Otra solo sobra si las ya conservadas cubren al menos el "
            f"{_pct(limites.cobertura_descarte)} de su contenido, muestran al menos el "
            f"{_pct(limites.encuadre_minimo)} de su encuadre y su nota no es más de "
            f"{limites.tolerancia_calidad:.2f} peor."
        )
    tabla = _respaldos(almacen, ficha)
    if tabla:
        lineas.append("Frente a las otras que se sugiere conservar:")
    return Apartado(
        "Sugerencia", "★ conservar" if ficha.sugerencia == CONSERVAR else "se puede descartar",
        lineas, tabla,
    )


def _respaldos(almacen: Almacen, ficha: Ficha) -> list[list[str]]:
    propio = ficha.archivo.id
    sugeridas = {
        f.archivo.id: f for f in almacen.fichas()
        if f.sugerencia == CONSERVAR and f.presente and f.archivo.id != propio
    }
    filas = []
    for r in almacen.relaciones(propio):
        otra = sugeridas.get(r.b if r.a == propio else r.a)
        if otra:
            filas.append((r.cobertura_a if r.a == propio else r.cobertura_b, r.distancia, otra))
    filas.sort(key=lambda x: (-x[0], x[1]))
    encuadre = max(ficha.medicion.encuadre, 0.05)
    tabla = [
        [f.archivo.ruta, _pct(cubre), _pct(f.medicion.encuadre / encuadre),
         f"{f.medicion.puntaje:.2f}" if f.medicion.pixeles else "–",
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


def _nota(grupo: Grupo, ficha: Ficha, ajustes: Configuracion) -> Apartado:
    m = ficha.medicion
    apartado = Apartado("Nota", f"{m.puntaje:.2f} de 1")
    n = _desglose(grupo, ficha, ajustes)
    if n is None:
        apartado.lineas.append("No quedó guardado con qué copias se comparó.")
        return apartado
    nominal = calidad.PESO_NOMINAL
    cuentas = [
        ("Detalle", f"{1 - nominal:.2f} × √({_mp(n.densidad)} / {_mp(n.mejor_densidad)}) + "
                    f"{nominal:.2f} × √({_mp(n.nominal)} / {_mp(n.mejor_nominal)})", n.detalle),
        ("Limpieza", "lleva fondo de relleno" if m.relleno else "ver «Limpieza y encuadre»", n.limpieza),
        ("Compresión", f"√{m.compresion:.2f}, ver «Bitrate y compresión»", n.compresion),
        ("Fluidez", f"{m.fps:.1f} / {n.tope_fps:.1f} fps distintos, como mucho 1"
         if n.tope_fps else "no se aplica a imágenes", n.fluidez),
    ]
    apartado.lineas.append(
        "Suma ponderada de cuatro valores de 0 a 1. En el detalle, cada archivo se divide entre el "
        "mejor del grupo: primero en píxeles efectivos y luego en declarados."
    )
    if abs(m.encuadre - 1) >= 0.005:
        apartado.lineas.append(
            f"Esos píxeles van divididos entre la parte de la escena que muestra ({_pct(m.encuadre)}), "
            "para que un recorte no gane por ir ampliado."
        )
    apartado.tabla = [["Parte", "Cuenta", "Valor", "Peso", "Suma"]] + [
        [parte, cuenta, f"{valor:.2f}", _pct(peso), f"{valor * peso:.3f}"]
        for (parte, cuenta, valor), peso in zip(cuentas, n.pesos, strict=True)
    ]
    if m.alterada:
        apartado.tabla.append(
            ["Alterada", "en espejo o con otro color que la mayoría", "", "", f"−{_penalizacion(m):.3f}"]
        )
    apartado.tabla.append(["Total", "", "", "", f"{m.puntaje:.3f}"])
    return apartado


def _detalle(almacen: Almacen, ficha: Ficha) -> Apartado:
    m = ficha.medicion
    apartado = Apartado("Detalle real", f"{_pct(m.detalle)} por lado", [
        "Se reduce el fotograma, se vuelve a ampliar y se mira cuánto se pierde. La menor escala que "
        "sobrevive es el detalle que había de verdad: un 540p ampliado a 1080p aguanta hasta el 50 %.",
    ])
    if m.prueba:
        medidas = ", ".join(map(_pct, m.detalles))
        apartado.lineas.append(
            f"Medido en {len(m.detalles)} fotogramas: {medidas}. Mediana: {_pct(m.detalle / m.ajuste)}."
            if len(m.detalles) > 1 else f"Medido en este archivo: {medidas}."
        )
        apartado.lineas += _curva(m, apartado)
        if abs(m.ajuste - 1) >= 0.005:
            referencia = almacen.archivo(m.referencia) if m.referencia else None
            apartado.lineas.append(
                "Unas escenas tienen más detalle que otras. Se corrige con la referencia del grupo"
                f"{f' ({referencia.ruta})' if referencia else ''}, medida en las mismas: "
                f"{_pct(m.detalle / m.ajuste)} × {m.ajuste:.2f} = {_pct(m.detalle)}."
            )
    util = _zona_util(ficha)
    contenido = m.pixeles / max(1.0, ficha.archivo.metadatos.ancho * ficha.archivo.metadatos.alto * util)
    apartado.lineas.append(
        f"Píxeles efectivos: {_medidas(ficha)} × {m.detalle:.2f}²"
        + (f" × {util:.2f} sin bandas" if util < 0.995 else "")
        + (f" × {contenido:.2f} sin el fondo de relleno" if contenido < 0.995 else "")
        + f" = {_mp(m.pixeles_efectivos)}, como un {_equivalente(ficha)} auténtico."
    )
    return apartado


def _curva(m: Medicion, apartado: Apartado) -> list[str]:
    p = m.prueba
    if not p or not p.errores:
        return ["Es demasiado pequeña para medirla: se da por buena al 100 %."]
    apartado.tabla = [["Reducido a", "Error al volver", f"Límite {p.limite:.2f}"]] + [
        [_pct(escala), f"{error:.2f}", "se nota" if error > p.limite else "no se nota"]
        for escala, error in p.errores
    ]
    cual = "La tabla es de esa medida"
    if len(m.detalles) > 1:
        cual = "La tabla es del más cercano a la mediana"
    if p.errores[-1][1] <= p.limite:
        return [f"{cual}: ni al {_pct(p.escala)}, la menor escala que se prueba, se nota la pérdida."]
    previa = p.errores[-2][0] if len(p.errores) > 1 else 1.0
    return [f"{cual}: el error cruza el límite entre el {_pct(previa)} y el {_pct(p.errores[-1][0])}, "
            f"y en proporción sale el {_pct(p.escala)}."]


def _resolucion(grupo: Grupo, ficha: Ficha, cifras: Sequence[dict] | None) -> Apartado:
    m, meta = ficha.medicion, ficha.archivo.metadatos
    apartado = Apartado("Resolución", _medidas(ficha), [
        f"Declara {_mp(meta.ancho * meta.alto)} y muestra {_mp(m.pixeles_efectivos)} efectivos.",
    ])
    otras = [f for f in grupo.fichas if f is not ficha and f.medicion.pixeles]
    mejor = max(otras, key=lambda f: f.medicion.pixeles_efectivos, default=None)
    if mejor:
        veces = mejor.medicion.pixeles_efectivos / max(1.0, m.pixeles_efectivos)
        apartado.lineas.append(
            f"De las demás, la de más detalle es {mejor.archivo.ruta}: {_medidas(mejor)} con "
            f"{_mp(mejor.medicion.pixeles_efectivos)} efectivos, {veces:.2f} veces los de esta."
        )
    apartado.lineas.append(
        "Una resolución engaña si otra copia más pequeña tiene más de "
        f"{VENTAJA_CLARA} veces sus píxeles efectivos."
    )
    if cifras is None:
        engano = None if grupo.desactualizado else inflada(ficha, grupo.fichas)
        return Apartado(apartado.titulo, apartado.resultado, [
            *apartado.lineas, *([_concluir(engano)] if engano else []),
        ])
    apartado.lineas += _conclusion(cifras, RESOLUCION)
    return apartado


def _fotogramas(ficha: Ficha, cifras: Sequence[dict] | None) -> Apartado:
    declarados, reales = ficha.archivo.metadatos.fps, ficha.medicion.fps
    parte = reales / declarados if declarados else 1.0
    return Apartado("Fotogramas", f"{reales:.1f} distintos por segundo", [
        "En los 2.5 segundos centrales se quitan los fotogramas casi iguales al anterior y se cuentan "
        f"los que quedan: {reales:.1f} por segundo de {declarados:.2f} declarados, el {_pct(parte)}.",
        f"Engaña si baja del {_pct(FPS_DISTINTOS)} y otra copia que declara menos fps muestra al menos "
        f"el {_pct(FPS_EQUIVALENTES)} de sus fotogramas distintos.",
        *_conclusion(cifras, FPS),
    ])


def _compresion(ficha: Ficha, cifras: Sequence[dict] | None) -> Apartado:
    a, m = ficha.archivo, ficha.medicion
    meta, bueno = a.metadatos, BITS_POR_PIXEL_BUENO[a.tipo]
    eficiencia = EFICIENCIA_CODEC.get(meta.codec, 1.0)
    bits = calidad.bits_por_pixel(a.tipo, meta, a.tamano, m.fps)
    if a.tipo == VIDEO:
        bitrate = meta.bitrate or a.tamano * 8 / max(meta.duracion, 0.1)
        resultado = texto_bitrate(bitrate)
        cuenta = f"{resultado} / ({_medidas(ficha)} × {max(m.fps, 1.0):.1f} fps distintos)"
        equivale = [f"El códec {meta.codec} cuenta ×{eficiencia:g} respecto a h264: "
                    f"rinde como {texto_bitrate(bitrate * eficiencia)}."]
        regla = [f"Engaña si otra copia con menos bitrate tiene más de {VENTAJA_CLARA} veces su detalle "
                 "real, o rinde esas veces más por usar un códec mejor."]
    else:
        resultado = f"{a.tamano / 1e6:.1f} MB en {meta.codec}"
        cuenta = f"{a.tamano * 8 / 1e6:.2f} Mbit / {_medidas(ficha)}"
        equivale = [f"El formato {meta.codec} cuenta ×{eficiencia:g} respecto a jpg."]
        regla = []
    return Apartado("Bitrate y compresión" if a.tipo == VIDEO else "Compresión", resultado, [
        *equivale,
        f"Bits por píxel: {cuenta} × {eficiencia:g} = {bits:.3f}.",
        f"Desde {bueno:g} se da por bueno, así que el valor es {min(1.0, bits / bueno):.2f} de 1.",
        *regla, *_conclusion(cifras, BITRATE),
    ])


def _limpieza(ficha: Ficha, ajustes: Configuracion) -> Apartado:
    m, tope = ficha.medicion, ajustes.calidad.superposicion_maxima
    bandas = 1 - _zona_util(ficha)
    rotulos = max(0.0, m.superposicion - calidad.PENALIZACION_BANDAS * bandas)
    limpieza = 0.0 if m.relleno else 1 - min(1.0, m.superposicion / tope)
    apartado = Apartado("Limpieza y encuadre", f"{limpieza:.2f} de 1", [
        f"Rótulos o marcas que otras copias no llevan: {_fino(rotulos)} de la imagen.",
        f"Bandas alrededor: {_fino(bandas)} de la imagen, que cuenta la décima parte.",
    ])
    if m.relleno:
        apartado.lineas.append("Rellena el marco con un fondo borroso o fijo: la limpieza queda en 0.")
    else:
        apartado.lineas.append(
            f"1 − {_fino(m.superposicion)} / {_fino(tope)} = {limpieza:.2f}, con mínimo 0."
        )
    apartado.lineas.append(
        f"Muestra el {_pct(m.encuadre)} de la escena que se ve en la referencia del grupo."
    )
    if m.alterada:
        apartado.lineas.append("Está en espejo o con otro color que la mayoría de las copias.")
    return apartado


def _duracion(ficha: Ficha, cifras: Sequence[dict] | None) -> Apartado:
    return Apartado(
        "Duración", f"{ficha.archivo.metadatos.duracion:.1f} s", _conclusion(cifras, DURACION)
    )
