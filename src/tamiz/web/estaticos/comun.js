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
export const nombreCorto = (ruta) => ruta.slice(ruta.lastIndexOf("/") + 1);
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

/* Las cifras en una línea, seguidas de los textos de `resto`. Sin colores: en qué destacan lo dicen los
   símbolos. */
export function enLinea(cifras, resto = []) {
  const partes = cifras.map((c) => (CON_UNIDAD.includes(c.clave) ? c.texto : `${c.nombre.toLowerCase()} ${c.texto}`));
  return [...partes, ...resto].join(" · ");
}

const EN_TARJETA = {
  imagen: ["resolucion", "detalle", "nota"], video: ["duracion", "resolucion", "fps", "bitrate", "detalle"],
};

/* Lo que se lee de un archivo en su tarjeta y en la vista previa. */
export const cifrasDeTarjeta = ({ tipo, cifras, codec, medicion }) => enLinea(
  cifras.filter((c) => EN_TARJETA[tipo].includes(c.clave)), [codec, ...(medicion.relleno ? ["fondo de relleno"] : [])]);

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

/* Un dibujo por cada métrica, por cada rasgo y por cada herramienta, para que ninguno se confunda con otro. */
const SIMBOLOS = {
  nota: { nombre: "Nota", trazo: "M8 2.500a7 7 0 0 0-7 7c0 1.400.400 2.700 1.100 3.800h11.800A7 7 0 0 0 15 9.500a7 7 0 0 0-7-7zm0 1.800a5.200 5.200 0 0 1 4.800 7.200H3.200A5.200 5.200 0 0 1 8 4.300zM11 6L8.800 11H7z" },
  resolucion: { nombre: "Resolución", trazo: "M1 3h14v10H1zm1.700 1.700v6.600h10.600V4.700zM4 6h3v1.300H5.300V9H4zm8 4H9V8.700h1.700V7H12z" },
  detalle: { nombre: "Detalle real", trazo: "M4.400 2.200h7.200L15 6.200l-7 8.300-7-8.300z" },
  efectivos: { nombre: "Píxeles efectivos", trazo: "M2 2h3.300v3.300H2zm4.350 0h3.300v3.300h-3.300zm4.350 0H14v3.300h-3.300zM2 6.350h3.300v3.300H2zm4.350 0h3.300v3.300h-3.300zm4.350 0H14v3.300h-3.300zM2 10.700h3.300V14H2zm4.350 0h3.300V14h-3.300zm4.350 0H14V14h-3.300z" },
  fps: { nombre: "Fotogramas por segundo", trazo: "M1 4.500h1.700v7H1zM4 3.200h1.700v9.600H4zM7 2h8v12H7zm1.700 1.700v8.600h4.600V3.700z" },
  bitrate: { nombre: "Bitrate", trazo: "M1.200 10h2.600v4H1.200zM4.900 7.400h2.600V14H4.900zM8.600 4.700h2.600V14H8.600zM12.300 2h2.600v12h-2.600z" },
  duracion: { nombre: "Duración", trazo: "M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm0 1.800a5.200 5.200 0 1 1 0 10.400A5.200 5.200 0 0 1 8 2.800zM7.100 4.300h1.700v3.300l2.300 1.500-.900 1.400-3.100-2z" },
  limpieza: { nombre: "Limpieza", trazo: "M8 1c2.900 3.500 4.800 6.100 4.800 8.600a4.800 4.800 0 0 1-9.600 0C3.200 7.100 5.100 4.500 8 1zM5 9.500a3 3 0 0 0 3 3.200v-1.400a1.700 1.700 0 0 1-1.600-1.800z" },
  encuadre: { nombre: "Encuadre", trazo: "M1.300 6V1.300H6v2.200H3.500V6zM10 1.300h4.700V6h-2.200V3.500H10zM1.300 10h2.200v2.500H6v2.200H1.300zM12.500 10h2.200v4.700H10v-2.200h2.500z" },
  propio: { nombre: "Contenido propio", trazo: "M6.200 1.600h3.600v4.600h4.600v3.600H9.800v4.600H6.200V9.800H1.600V6.200h4.600z" },
  identica: { nombre: "Copia exacta", trazo: "M1.500 1.500h9v3h4v10h-9v-3h-4zm1.700 1.700v6.600h2.300V4.500h3.300V3.200zm4 3v6.600h5.600V6.200z" },
  alterada: { nombre: "Alterada", trazo: "M7 2v12H1zM9 2l6 12H9zm1.600 6.800v3.600h1.800z" },
  duda: { nombre: "Por confirmar", trazo: "M4 5.400C4 3 5.700 1.500 8.100 1.500s4 1.400 4 3.500c0 1.600-.800 2.400-1.900 3.200-.800.600-1 .900-1 1.700v.400H6.800v-.700c0-1.400.600-2.100 1.700-2.900.800-.600 1.100-.900 1.100-1.600 0-.800-.600-1.300-1.500-1.300-1 0-1.600.600-1.700 1.600zM6.700 11.800h2.600v2.600H6.700z" },
  compilado: { nombre: "Cubre un compilado", trazo: "M1 2.500h14v11H1zM2.800 4.200v1.700h1.600V4.200zm0 2.900v1.800h1.600V7.100zm0 3v1.700h1.600v-1.700zM11.600 4.200v1.700h1.600V4.200zm0 2.900v1.800h1.600V7.100zm0 3v1.700h1.600v-1.700zM6 4.200v7.600h4V4.200z" },
  camara: { nombre: "Extraer el fotograma", trazo: "M5.400 2.600h5.200l1 1.900H15v9H1v-9h3.400zM8 5.800a3.300 3.300 0 1 0 0 6.600 3.300 3.300 0 0 0 0-6.600zM8 7.300a1.800 1.800 0 1 1 0 3.600 1.800 1.800 0 0 1 0-3.600z" },
  parecidos: { nombre: "Ordenar los grupos por parecido", trazo: "M6 3a5 5 0 1 0 0 10A5 5 0 0 0 6 3zm0 1.500a3.500 3.500 0 1 1 0 7 3.500 3.500 0 0 1 0-7zM10 3c-.500 0-1 .100-1.500.200A6 6 0 0 1 10 4.500a3.500 3.500 0 1 1 0 7 6 6 0 0 1-1.500 1.300A5 5 0 1 0 10 3z" },
  lente: { nombre: "Lupa", trazo: "M6.800 1.200a5.600 5.600 0 1 0 3.300 10.100l3.300 3.300 1.400-1.400-3.300-3.300A5.600 5.600 0 0 0 6.800 1.200zm0 1.800a3.800 3.800 0 1 1 0 7.600 3.800 3.800 0 0 1 0-7.600z" },
  caja: { nombre: "Caja", trazo: "M1.500 2.300h13v3.500h-13zM2.500 6.900h11v6.800h-11zM6 8.400V10h4V8.400z" },
  sala: { nombre: "Sala", trazo: "M5.300 1.300h5.400v1.600H10v3.600l3.900 6.200c.700 1-.100 2.200-1.200 2.200H3.300c-1.100 0-1.900-1.200-1.200-2.200L6 6.500V2.900h-.700zM7.600 2.900v4L6.100 9.300h3.800L8.400 6.900v-4z" },
  papelera: { nombre: "Papelera", trazo: "M6 1h4v1.400h4v1.700H2V2.400h4zM3.200 5.200h9.600L12 15H4zM6 6.900l.300 6.400h1.100l-.200-6.400zm2.800 0l-.200 6.400h1.100l.300-6.400z" },
  tocar: { nombre: "Reproducir", trazo: "M3.500 1.800l10.500 6.200-10.500 6.200z" },
  pausar: { nombre: "Pausar", trazo: "M3 2h3.600v12H3zM9.400 2H13v12H9.400z" },
  parar: { nombre: "Detener", trazo: "M2.800 2.800h10.400v10.400H2.800z" },
  tarjetas: { nombre: "Tarjetas", trazo: "M1.500 1.500h5.700v7.500H1.500zM8.800 1.500h5.700v7.500H8.800zM1.500 10.600h5.700v3.900H1.500zM8.800 10.600h5.700v3.900H8.800z" },
  televisores: { nombre: "Televisores", trazo: "M1 2h14v9.500H1zm1.700 1.700v6.100h10.600V3.700zM5 12.700h6v1.600H5z" },
  pistas: { nombre: "Pistas", trazo: "M1 2.300h9v2.800H1zM4 6.600h11v2.800H4zM2.500 10.900h7v2.800h-7z" },
  historial: { nombre: "Historial", trazo: "M8.600 2a6 6 0 0 0-5.700 4.100L1.300 5.200.900 10.200l4.600-2.100-1.200-.800a4.400 4.400 0 1 1 1 4.200l-1.200 1.200A6 6 0 1 0 8.600 2zM7.800 4.900h1.500v2.900l2 1.300-.800 1.300-2.700-1.800z" },
};

export const dibujar = (clase) => dibujo(SIMBOLOS[clase].trazo);

/* Un dibujo de 16 por 16 a partir de sus trazos. */
export function dibujo(...trazos) {
  const espacio = "http://www.w3.org/2000/svg";
  const nodo = document.createElementNS(espacio, "svg");
  nodo.setAttribute("viewBox", "0 0 16 16");
  nodo.ariaHidden = "true";
  for (const d of trazos) {
    const trazo = document.createElementNS(espacio, "path");
    trazo.setAttribute("d", d);
    trazo.setAttribute("fill-rule", "evenodd");
    nodo.append(trazo);
  }
  return nodo;
}

export function simbolo(clase, texto, etiqueta = "span", nombre = SIMBOLOS[clase].nombre) {
  const nodo = crear(etiqueta, { className: `simbolo ${clase}` }, dibujar(clase));
  return explicable(nodo, texto, nombre);
}

/* Un botón pequeño con su dibujo, junto al de información. */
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
    imagen.dataset.fallo = "si";
    imagen.src = miniatura;
  };
  return imagen;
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

/* Dos pulsaciones seguidas en un botón no cuentan. */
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
