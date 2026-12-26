export const $ = (id) => document.getElementById(id);

export const crear = (etiqueta, propiedades = {}, ...hijos) => {
  const nodo = Object.assign(document.createElement(etiqueta), propiedades);
  nodo.append(...hijos);
  return nodo;
};

export const TIPOS = {
  video: { etiqueta: "Video", uno: "video", varios: "videos" },
  imagen: { etiqueta: "Imágenes", uno: "imagen", varios: "imágenes" },
  compilado: { etiqueta: "Compilado", uno: "compilado", varios: "compilados" },
};
export const contar = (n, tipo) => `${n} ${n === 1 ? TIPOS[tipo].uno : TIPOS[tipo].varios}`;
export const mb = (octetos) => `${(octetos / 1e6).toFixed(1)} MB`;

export async function pedir(ruta, cuerpo) {
  const opciones = cuerpo && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo),
  };
  const respuesta = await fetch(ruta, opciones);
  if (!respuesta.ok) {
    const { error } = await respuesta.json().catch(() => ({}));
    throw new Error(error ?? `${ruta}: ${respuesta.status}`);
  }
  return respuesta.json();
}

export async function intentar(accion) {
  try {
    await accion();
  } catch (error) {
    avisar(error.message);
  }
}

/* Pone los elementos en el orden de `ids`; los que han llegado después, al final. */
export function ordenar(elementos, ids) {
  if (!ids) return elementos;
  const lugar = (x) => (ids.includes(x.id) ? ids.indexOf(x.id) : ids.length);
  return elementos.sort((a, b) => lugar(a) - lugar(b));
}

/* Las que se entienden sin decir qué son. */
const CON_UNIDAD = ["duracion", "resolucion", "fps", "bitrate", "peso"];

/* El valor, con el color de lo que es en su grupo. Lo especial se explica al instante; el resto,
   con el rótulo normal del navegador. */
export function valor(c) {
  const nodo = crear(c.marca ? "b" : "span", {
    className: c.marca ?? "", title: c.nota, textContent: c.texto,
  });
  return c.marca === "especial" ? explicable(nodo, c.nota) : nodo;
}

/* Las cifras en una línea, seguidas de los textos de `resto`. */
export function enLinea(cifras, resto = []) {
  const partes = [
    ...cifras.map((c) => (CON_UNIDAD.includes(c.clave) ? [valor(c)] : [`${c.nombre.toLowerCase()} `, valor(c)])),
    ...resto.map((texto) => [texto]),
  ];
  return partes.flatMap((parte, i) => [...(i ? [" · "] : []), ...parte]);
}

const SIEMPRE = ["resolucion", "peso", "detalle", "nota"];
const SI_DESTACAN = ["limpieza", "encuadre"];

/* Lo que se lee de una imagen, en su tarjeta y en la vista previa. */
export function cifrasDeImagen({ cifras, codec, medicion }) {
  const elegidas = cifras.filter((c) => SIEMPRE.includes(c.clave)
    || (c.marca && SI_DESTACAN.includes(c.clave)));
  const resto = [codec];
  if (medicion.relleno) resto.push("fondo de relleno");
  if (medicion.alterada) resto.push("espejo o color distinto al resto");
  return enLinea(elegidas, resto);
}

export function describir(a) {
  const m = a.medicion;
  const datos = [`${a.ancho}×${a.alto}`, a.codec, `${(a.tamano / 1e6).toFixed(1)} MB`];
  if (a.duracion) datos.splice(1, 0, `${a.duracion.toFixed(1)} s`);
  if (!m.puntaje) return datos.join(" · ");
  datos.push(`nota ${m.puntaje.toFixed(2)}`);
  if (m.detalle < 0.75) datos.push(`detalle real ${Math.round(100 * m.detalle)} %`);
  if (m.superposicion > 0.005) datos.push(`rótulos ${(100 * m.superposicion).toFixed(1)} %`);
  if (m.encuadre < 0.85) datos.push(`encuadre ${Math.round(100 * m.encuadre)} %`);
  if (m.relleno) datos.push("fondo de relleno");
  if (m.alterada) datos.push("espejo o color distinto al resto");
  return datos.join(" · ");
}

/* La equis marca el archivo para descartarlo. Uno puede tener varias (en su pista y en su
   televisor): `decidir` guarda el cambio y llama a `reflejar`, que las pone todas de acuerdo.
   Lo que está en espera no se descarta: no lleva ninguna. */
export function equis(archivo, decidir) {
  if (archivo.enEspera) return new DocumentFragment();
  const entrada = crear("input", {
    type: "checkbox", checked: archivo.descartado, title: "Marcar para descartar",
    ariaLabel: `Marcar para descartar ${archivo.ruta}`,
  });
  entrada.onchange = async () => {
    entrada.disabled = true;
    try {
      await decidir(entrada.checked ? [archivo] : [], entrada.checked ? [] : [archivo]);
    } catch {
      avisar("No se pudo guardar la selección.");
    }
    reflejar(archivo);
    entrada.disabled = false;
  };
  const nodo = crear("label", { className: "equis" }, entrada);
  nodo.dataset.decide = archivo.id;
  return nodo;
}

/* Lo que lleve `refleja` se oscurece cuando el archivo está descartado. */
export function reflejable(nodo, archivo) {
  nodo.dataset.refleja = archivo.id;
  nodo.dataset.descartado = archivo.descartado;
  return nodo;
}

export function reflejar(archivo) {
  for (const nodo of document.querySelectorAll(`[data-decide="${archivo.id}"]`)) {
    nodo.querySelector("input").checked = archivo.descartado;
  }
  for (const nodo of document.querySelectorAll(`[data-refleja="${archivo.id}"]`)) {
    nodo.dataset.descartado = archivo.descartado;
  }
}

/* Nada, si no se sugiere conservarlo. */
export function estrella(archivo) {
  if (!archivo.sugerido) return [];
  const nodo = crear("span", { className: "estrella", textContent: "★" });
  return [explicable(nodo, `Se sugiere conservarlo: ${archivo.motivo}`)];
}

/* Dos pulsaciones seguidas en la equis o en la información no cuentan. */
export function alDobleClic(nodo, accion) {
  nodo.ondblclick = (e) => {
    if (e.target.closest("button, label")) return;
    getSelection()?.removeAllRanges();
    accion();
  };
}

let relevo = 0;
export function avisar(texto) {
  $("aviso").textContent = texto;
  $("aviso").hidden = false;
  clearTimeout(relevo);
  relevo = setTimeout(() => { $("aviso").hidden = true; }, 5000);
}

/* Explicación inmediata al pasar el ratón. Va suelta en la página para que nada la recorte. */
export function explicable(nodo, texto) {
  nodo.title = ""; // Vacío a propósito: tapa el del contenedor.
  nodo.ariaLabel = `${nodo.textContent}: ${texto}`;
  nodo.onpointerenter = () => {
    const globo = $("globo");
    globo.textContent = texto;
    // Como popover, queda también por encima de la tarjeta de cálculo.
    globo.showPopover();
    const caja = nodo.getBoundingClientRect();
    const arriba = caja.bottom + 6 + globo.offsetHeight > innerHeight;
    globo.style.left = `${Math.max(8, Math.min(caja.left, innerWidth - globo.offsetWidth - 8))}px`;
    globo.style.top = `${arriba ? caja.top - 6 - globo.offsetHeight : caja.bottom + 6}px`;
  };
  nodo.onpointerleave = ocultarGlobo;
  return nodo;
}

export function ocultarGlobo() {
  $("globo").hidePopover();
}
