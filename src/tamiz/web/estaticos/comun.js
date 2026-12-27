export const $ = (id) => document.getElementById(id);

export const crear = (etiqueta, propiedades = {}, ...hijos) => {
  const nodo = Object.assign(document.createElement(etiqueta), propiedades);
  nodo.append(...hijos);
  return nodo;
};

export const TIPOS = {
  video: { etiqueta: "Video", uno: "video", varios: "videos" },
  imagen: { etiqueta: "Imágenes", uno: "imagen", varios: "imágenes" },
  mixto: { etiqueta: "Mixto", uno: "archivo", varios: "archivos" },
  compilado: { etiqueta: "Compilado", uno: "compilado", varios: "compilados" },
};
export const contar = (n, tipo) => `${n} ${n === 1 ? TIPOS[tipo].uno : TIPOS[tipo].varios}`;
export const tipoDe = (archivos) => (new Set(archivos.map((a) => a.tipo)).size === 1 ? archivos[0].tipo : "mixto");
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

/* Como `pedir`, para lo que tarda: el servidor manda una línea por cada paso, que recibe `alAvanzar`, y
   la última trae el resultado o el error. */
export async function pedirConAvance(ruta, cuerpo, alAvanzar) {
  const respuesta = await fetch(ruta, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo),
  });
  if (!respuesta.ok) throw new Error(`${ruta}: ${respuesta.status}`);
  const lector = respuesta.body.pipeThrough(new TextDecoderStream()).getReader();
  let pendiente = "";
  for (;;) {
    const { done: acabado, value: texto } = await lector.read();
    if (acabado) throw new Error("Se ha cortado la conexión con Tamiz antes de terminar.");
    const lineas = (pendiente + texto).split("\n");
    pendiente = lineas.pop();
    for (const paso of lineas.map((linea) => JSON.parse(linea))) {
      if (paso.error) throw new Error(paso.error);
      if (paso.hecho) return paso.hecho;
      alAvanzar(paso);
    }
  }
}

/* Con uno abierto, los atajos de la página no son para ella. */
export const hayDialogo = () => document.querySelector("dialog[open]") !== null;

/* Devuelve si ha salido bien. */
export async function intentar(accion) {
  try {
    await accion();
    return true;
  } catch (error) {
    avisar(error.message);
    return false;
  }
}

/* Pone los elementos en el orden de `ids`; los que han llegado después, al final. */
export function ordenar(elementos, ids) {
  if (!ids) return elementos;
  const lugar = (x) => (ids.includes(x.id) ? ids.indexOf(x.id) : ids.length);
  return elementos.sort((a, b) => lugar(a) - lugar(b));
}

/* Lleva los de `ids` al sitio de `destino`. Uno solo se cambia por él, y así los demás no se mueven;
   varios se colocan juntos a su lado. */
export function recolocar(elementos, ids, destino) {
  const lugar = (id) => elementos.findIndex((x) => x.id === id);
  if (ids.length === 1) {
    const [i, j] = [lugar(ids[0]), lugar(destino)];
    return elementos.with(i, elementos[j]).with(j, elementos[i]);
  }
  const resto = elementos.filter((x) => !ids.includes(x.id));
  const despues = lugar(ids[0]) < lugar(destino) ? 1 : 0;
  const hueco = resto.findIndex((x) => x.id === destino) + despues;
  return resto.toSpliced(hueco, 0, ...elementos.filter((x) => ids.includes(x.id)));
}

/* Las que se entienden sin decir qué son. */
const CON_UNIDAD = ["duracion", "resolucion", "fps", "bitrate"];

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

const SIEMPRE = ["resolucion", "detalle", "nota"];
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
  const datos = [`${a.ancho}×${a.alto}`, a.codec];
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

/* Un símbolo por cada cosa que se dice de un archivo, para que ninguna tape a otra. */
const SIMBOLOS = {
  mejor: { nombre: "La mejor copia", trazo: "M8 1.2l2.1 4.4 4.8.6-3.6 3.3 1 4.8L8 11.9l-4.3 2.4 1-4.8L1.1 6.2l4.8-.6z" },
  calidad: { nombre: "Más calidad", trazo: "M4.4 2.2h7.2L15 6.2l-7 8.3-7-8.3z" },
  encuadre: { nombre: "Más encuadre", trazo: "M1.3 6V1.3H6v2.2H3.5V6zM10 1.3h4.7V6h-2.2V3.5H10zM1.3 10h2.2v2.5H6v2.2H1.3zM12.5 10h2.2v4.7H10v-2.2h2.5z" },
  propio: { nombre: "Contenido propio", trazo: "M6.2 1.6h3.6v4.6h4.6v3.6H9.8v4.6H6.2V9.8H1.6V6.2h4.6z" },
  duda: { nombre: "Por confirmar", trazo: "M4 5.4C4 3 5.7 1.5 8.1 1.5s4 1.4 4 3.5c0 1.6-.8 2.4-1.9 3.2-.8.6-1 .9-1 1.7v.4H6.8v-.7c0-1.4.6-2.1 1.7-2.9.8-.6 1.1-.9 1.1-1.6 0-.8-.6-1.3-1.5-1.3-1 0-1.6.6-1.7 1.6zM6.7 11.8h2.6v2.6H6.7z" },
  camara: { nombre: "Extraer el fotograma", trazo: "M5.4 2.6h5.2l1 1.9H15v9H1v-9h3.4zM8 5.8a3.3 3.3 0 1 0 0 6.6 3.3 3.3 0 0 0 0-6.6zM8 7.3a1.8 1.8 0 1 1 0 3.6 1.8 1.8 0 0 1 0-3.6z" },
  parecidos: { nombre: "Ordenar los grupos por parecido", trazo: "M6 3a5 5 0 1 0 0 10A5 5 0 0 0 6 3zm0 1.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7zM10 3c-.5 0-1 .1-1.5.2A6 6 0 0 1 10 4.5a3.5 3.5 0 1 1 0 7 6 6 0 0 1-1.5 1.3A5 5 0 1 0 10 3z" },
  compilado: { nombre: "Cubre un compilado", trazo: "M1 2.5h14v11H1zM2.8 4.2v1.7h1.6V4.2zm0 2.9v1.8h1.6V7.1zm0 3v1.7h1.6v-1.7zM11.6 4.2v1.7h1.6V4.2zm0 2.9v1.8h1.6V7.1zm0 3v1.7h1.6v-1.7zM6 4.2v7.6h4V4.2z" },
};

const dibujar = (clase) => dibujo(SIMBOLOS[clase].trazo);

/* Un dibujo de 16 por 16 a partir de su trazo. */
export function dibujo(d) {
  const espacio = "http://www.w3.org/2000/svg";
  const nodo = document.createElementNS(espacio, "svg");
  const trazo = document.createElementNS(espacio, "path");
  nodo.setAttribute("viewBox", "0 0 16 16");
  nodo.ariaHidden = "true";
  trazo.setAttribute("d", d);
  trazo.setAttribute("fill-rule", "evenodd");
  nodo.append(trazo);
  return nodo;
}

export function simbolo(clase, texto, etiqueta = "span", nombre = SIMBOLOS[clase].nombre) {
  const nodo = crear(etiqueta, { className: `simbolo ${clase}` }, dibujar(clase));
  return explicable(nodo, texto, nombre);
}

/* Un botón pequeño con su dibujo, junto a los de información y descartar. */
export function utilidad(clase, titulo, alPulsar) {
  const boton = crear("button", { type: "button", className: `utilidad ${clase}`, title: titulo, ariaLabel: titulo },
    dibujar(clase));
  boton.onclick = () => alPulsar(boton);
  return boton;
}

/* Si el navegador no sabe abrirla, al menos su miniatura. */
export function crearImagen({ id, ruta, miniatura }) {
  const imagen = crear("img", { alt: ruta, draggable: false, src: `/medio/${id}` });
  imagen.onerror = () => {
    imagen.onerror = null;
    imagen.src = miniatura;
  };
  return imagen;
}

/* Las razones para conservarlo y, si algún compilado lo necesita, el botón que lleva a esa parte.
   `irAUso(uso)` la enseña. */
export function insignias(archivo, irAUso, usos = archivo.usos) {
  const nodos = archivo.senas.map(({ clase, texto }) => simbolo(clase, `Se sugiere conservarlo: ${texto}.`));
  if (usos.length) nodos.push(botonDeCompilado(usos, (uso) => irAUso(uso, archivo.id)));
  return crear("div", { className: "insignias" }, ...nodos);
}

function botonDeCompilado(usos, irAUso) {
  const [primero] = usos;
  const uno = usos.length === 1;
  const papel = primero.papel[0].toUpperCase() + primero.papel.slice(1);
  const boton = simbolo("compilado", uno ? `${papel} del compilado ${primero.nombre}. Pulsa para ver esa parte.`
    : `La necesitan ${usos.length} compilados. Pulsa para elegir cuál ver.`, "button");
  boton.type = "button";
  if (!uno) boton.append(String(usos.length));
  boton.onclick = () => {
    ocultarGlobo();
    if (uno) irAUso(primero);
    else abrirMenu(boton, usos.map((u) => ({ texto: u.nombre, detalle: u.papel, alElegir: () => irAUso(u) })));
  };
  return boton;
}

/* Una lista corta junto al botón que la pide. Se cierra sola al pulsar fuera. `elegida` señala la opción
   que ya está puesta; `titulo` y `nota` van antes y después de la lista. */
export function abrirMenu(boton, opciones, { titulo, nota } = {}) {
  const menu = $("menu");
  menu.replaceChildren(
    ...(titulo ? [crear("p", { className: "titulo", textContent: titulo })] : []),
    ...opciones.map(({ texto, detalle, alElegir, elegida }) => crear("button", {
      type: "button", ariaCurrent: elegida ? "true" : null, onclick: () => { menu.hidePopover(); alElegir(); },
    }, texto, crear("small", { textContent: detalle }))),
    ...(nota ? [crear("p", { textContent: nota })] : []),
  );
  menu.showPopover();
  const caja = boton.getBoundingClientRect();
  menu.style.left = `${Math.max(8, Math.min(caja.left, innerWidth - menu.offsetWidth - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(caja.bottom + 4, innerHeight - menu.offsetHeight - 8))}px`;
  menu.querySelector("button").focus();
}

/* Avisa de que lo que se ve no es el archivo tal cual. Oculto hasta que ocurre. */
export function rotuloDeConversion() {
  const nodo = crear("span", { className: "convertido", hidden: true, textContent: "convertido" });
  return {
    nodo,
    mostrar(codec) {
      nodo.hidden = false;
      explicable(nodo, `El navegador no sabe leer este formato (${codec}), así que se ve una copia que se convierte `
        + "sobre la marcha. El archivo no cambia, y sus medidas son las del original.");
    },
  };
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
/* Con `fijo` se queda hasta el siguiente aviso. Al volver a mostrarlo queda por encima de cualquier ventana. */
export function avisar(texto, fijo = false) {
  $("aviso").textContent = texto;
  $("aviso").hidePopover();
  $("aviso").showPopover();
  clearTimeout(relevo);
  if (!fijo) relevo = setTimeout(() => $("aviso").hidePopover(), 5000);
}

/* Explicación inmediata al pasar el ratón. Va suelta en la página para que nada la recorte. */
export function explicable(nodo, texto, nombre = nodo.textContent) {
  nodo.title = ""; // Vacío a propósito: tapa el del contenedor.
  nodo.ariaLabel = texto.startsWith(nombre) ? texto : `${nombre}: ${texto}`;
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
