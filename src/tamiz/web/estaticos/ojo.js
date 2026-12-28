/* El ojo de cada pista y de cada tarjeta: qué se mira y con quién se compara.

   Visible es lo normal. Opaco sigue a la vista, atenuado, pero ya no cuenta para decir quién tiene más o
   menos de algo. Oculto tampoco cuenta y además deja su televisor libre. Solo cambia lo que se ve: no se
   guarda y al recargar la página todo vuelve a ser visible. */

import { crear, dibujo } from "./comun.js";

const OJO = "M8 3C4.400 3 1.700 5.300.600 8c1.100 2.700 3.800 5 7.400 5s6.300-2.300 7.400-5C14.300 5.300 11.600 3 8 3zm0 1.600c2.600 0 4.700 1.500 5.700 3.400-1 1.900-3.100 3.400-5.700 3.400S3.300 9.900 2.300 8c1-1.900 3.100-3.400 5.700-3.400zM8 5.800a2.200 2.200 0 1 0 0 4.400 2.200 2.200 0 0 0 0-4.400z";
const LINEA = "M2.200 1.100l12.700 12.700-1.100 1.100L1.100 2.200z";
const CRUZ = "M13.800 1.100l1.100 1.100L2.200 14.900l-1.100-1.100z";

const ESTADOS = {
  visible: { trazos: [OJO], siguiente: "opaco", titulo: "Visible. Pulsa para dejarlo opaco: se ve atenuado y no se compara con los demás" },
  opaco: { trazos: [OJO, LINEA], siguiente: "oculto", titulo: "Opaco: no se compara con los demás. Pulsa para ocultarlo" },
  oculto: { trazos: [OJO, LINEA, CRUZ], siguiente: "visible", titulo: "Oculto: ni se ve ni se compara. Pulsa para que vuelva" },
};

/* Los que no son visibles, por su id. */
const estados = new Map();

export const estadoDe = ({ id }) => estados.get(id) ?? "visible";
export const estaOculto = (archivo) => estadoDe(archivo) === "oculto";
export const siguienteEstado = (archivo) => ESTADOS[estadoDe(archivo)].siguiente;

/* Los que no cuentan al comparar, como lista y como parte de una dirección. */
export const apartados = () => [...estados.keys()];
export const sinApartados = () => (estados.size ? `?fuera=${apartados().join(",")}` : "");

export function ponerEstado(archivos, estado) {
  for (const { id } of archivos) {
    if (estado === "visible") estados.delete(id);
    else estados.set(id, estado);
  }
  for (const nodo of document.querySelectorAll("[data-refleja]")) reflejar(nodo);
  for (const boton of document.querySelectorAll("[data-mira]")) pintar(boton);
}

const reflejar = (nodo) => { nodo.dataset.ojo = estadoDe({ id: Number(nodo.dataset.refleja) }); };

/* Lo que lleve `refleja` se atenúa según el ojo de su archivo. */
export function reflejable(nodo, archivo) {
  nodo.dataset.refleja = archivo.id;
  reflejar(nodo);
  return nodo;
}

function pintar(boton) {
  const estado = estadoDe({ id: Number(boton.dataset.mira) });
  boton.dataset.estado = estado;
  boton.title = ESTADOS[estado].titulo;
  boton.ariaLabel = `${ESTADOS[estado].titulo}. ${boton.dataset.ruta}`;
  boton.replaceChildren(dibujo(...ESTADOS[estado].trazos));
}

export function botonOjo(archivo, alPulsar) {
  const boton = crear("button", { type: "button", className: "utilidad ojo", onclick: () => alPulsar(archivo) });
  boton.dataset.mira = archivo.id;
  boton.dataset.ruta = archivo.ruta;
  pintar(boton);
  return boton;
}
