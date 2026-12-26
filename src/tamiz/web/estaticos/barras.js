/* Las barras que reparten el espacio: el alto entre televisores y pistas, y el ancho del panel
   izquierdo y de la vista previa. Se recuerdan; con doble clic vuelven a su sitio.

   Aquí solo se guarda la medida en una variable de CSS, que es quien pone la inicial y los topes. */

import { $ } from "./comun.js";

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

const limitar = (x, minimo, maximo) => Math.max(minimo, Math.min(maximo, x));

function repartirAltura(barra, clave, nodo, teles, linea) {
  deslizar(barra, clave, nodo, "--reparto", "", (_, y) => {
    const arriba = teles.getBoundingClientRect().top;
    const alto = linea.getBoundingClientRect().bottom - arriba;
    const mandos = linea.getBoundingClientRect().top - barra.getBoundingClientRect().top;
    return limitar(y - arriba, MINIMO_PX, alto - mandos - MINIMO_PX) / alto;
  });
}
repartirAltura($("horizonte"), "tamiz.reparto", $("pistas"), $("monitores"), $("recorrido"));
repartirAltura(
  $("horizonte-compilado"), "tamiz.reparto-compilados", $("montaje"), $("cine"), $("linea-compilado"));
// En proporción a la ventana, para que sigan valiendo si cambia de tamaño.
deslizar($("borde-panel"), "tamiz.panel", document.body, "--panel-izquierdo", "vw",
  (x) => limitar((100 * x) / innerWidth, 5, 60));
deslizar($("borde-montajes"), "tamiz.montajes", $("compilados"), "--montajes", "cqw", (x) => {
  const caja = $("compilados").getBoundingClientRect();
  return limitar((100 * (x - caja.left)) / caja.width, 5, 60);
});
deslizar($("borde-visor"), "tamiz.visor", $("doble"), "--vista-previa", "cqw", (x) => {
  const caja = $("doble").getBoundingClientRect();
  return limitar((100 * (caja.right - x - $("borde-visor").offsetWidth)) / caja.width, 5, 95);
});
