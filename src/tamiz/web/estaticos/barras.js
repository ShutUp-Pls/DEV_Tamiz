/* Las barras que reparten el espacio fuera de la vista de los grupos, que tiene las suyas en `acople.js`: el
   ancho del panel izquierdo y, en los compilados, el de la lista y el alto de las pantallas. Se recuerdan;
   con doble clic vuelven a su sitio.

   Aquí solo se guarda la medida en una variable de CSS, que es quien pone la inicial y los topes. */

import { $ } from "./comun.js";
import { limitar } from "./tiempo.js";

const MINIMO_PX = 90;

/* `medir(x, y)` recibe dónde quedaría la esquina de la barra y devuelve el valor de la variable. */
function deslizar(barra, clave, nodo, variable, unidad, medir) {
  const poner = (valor) => nodo.style.setProperty(variable, valor === null ? "" : `${valor}${unidad}`);
  let agarre = null;
  barra.onpointerdown = (e) => {
    if (e.button) return;
    e.preventDefault();
    barra.setPointerCapture(e.pointerId);
    const caja = barra.getBoundingClientRect();
    agarre = { x: e.clientX - caja.left, y: e.clientY - caja.top };
  };
  barra.onpointermove = (e) => {
    if (!barra.hasPointerCapture(e.pointerId)) return;
    const valor = medir(e.clientX - agarre.x, e.clientY - agarre.y);
    poner(valor);
    localStorage.setItem(clave, valor);
  };
  barra.ondblclick = () => {
    localStorage.removeItem(clave);
    poner(null);
  };
  poner(Number(localStorage.getItem(clave)) || null);
}

// Lo que ocupa cada uno, en proporción a lo que hay entre los dos.
deslizar($("horizonte-compilado"), "tamiz.reparto-compilados", $("montaje"), "--reparto", "", (_, y) => {
  const [barra, linea] = [$("horizonte-compilado"), $("linea-compilado")].map((n) => n.getBoundingClientRect());
  const arriba = $("cine").getBoundingClientRect().top;
  const alto = linea.bottom - arriba;
  return limitar(y - arriba, MINIMO_PX, alto - (linea.top - barra.top) - MINIMO_PX) / alto;
});
// En proporción a la ventana, para que sigan valiendo si cambia de tamaño.
deslizar($("borde-panel"), "tamiz.panel", document.body, "--panel-izquierdo", "vw",
  (x) => limitar((100 * x) / innerWidth, 5, 60));
deslizar($("borde-montajes"), "tamiz.montajes", $("compilados"), "--montajes", "cqw", (x) => {
  const caja = $("compilados").getBoundingClientRect();
  return limitar((100 * (x - caja.left)) / caja.width, 5, 60);
});
