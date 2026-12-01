import LegalSchema from "@/components/LegalSchema";

export const metadata = { title: "Términos de uso · Entre Interiores" };

export default function TerminosUso() {
  return (
    <>
      <LegalSchema path="/legal/terminos" name="Términos de uso" />
      <h1>Términos de uso</h1>
      <p>Última actualización: 2 de diciembre de 2026 · Versión: 2026-05-02.</p>

      <h2>1. Aceptación</h2>
      <p>
        Al usar Entre Interiores aceptas estos términos. Si no estás de
        acuerdo, no utilices el servicio. Cuando creas una cuenta marcas
        explícitamente la aceptación; al hacerlo registramos la versión
        vigente, la fecha y la IP.
      </p>

      <h2>2. Cuenta de usuario</h2>
      <ul>
        <li>El registro requiere ser mayor de 16 años.</li>
        <li>Tu email debe ser real y de tu titularidad · sin verificarlo no podrás iniciar sesión.</li>
        <li>
          Tu contraseña es personal e intransferible. No la compartas. Si
          sospechas que se ha visto comprometida, cámbiala desde{" "}
          <a href="/olvide-password">¿olvidaste tu contraseña?</a>.
        </li>
        <li>Eres responsable de la actividad realizada desde tu cuenta. Si detectamos uso fraudulento, podemos suspenderla cautelarmente.</li>
      </ul>

      <h2>3. Uso aceptable</h2>
      <p>Te comprometes a no:</p>
      <ul>
        <li>
          Reproducir, redistribuir o copiar masivamente las letras o los
          análisis fan fuera de este sitio. El uso es personal y consultivo.
        </li>
        <li>
          Realizar scraping automatizado sin permiso (rate-limited
          técnicamente y desaconsejado).
        </li>
        <li>
          Atacar la integridad o disponibilidad del servicio (intentos de
          intrusión, brute-force, denegación de servicio…).
        </li>
        <li>Suplantar a otra persona ni registrarse con datos falsos.</li>
        <li>
          Usar el servicio para fines ilícitos o que vulneren derechos de
          terceros.
        </li>
      </ul>

      <h2>4. Donaciones</h2>
      <p>
        Las donaciones a través de Patreon o Ko-fi son{" "}
        <strong>voluntarias</strong>. Su único fin es contribuir a los costes
        de infraestructura y mantenimiento. No otorgan derecho a contenido
        adicional protegido por copyright ni a servicios premium
        contractuales.
      </p>

      <h2>5. Propiedad intelectual</h2>
      <p>
        Las letras citadas pertenecen a sus autores y a las editoriales que
        gestionan los derechos. Se incluyen al amparo del derecho de cita
        (LPI art. 32). Los análisis fan agregados pertenecen a sus autores
        originales (comunidades, blogs, foros) y se redistribuyen bajo
        licencia{" "}
        <a
          href="https://creativecommons.org/licenses/by-nc-sa/3.0/"
          target="_blank"
          rel="noreferrer"
        >
          CC-BY-NC-SA 3.0
        </a>{" "}
        con atribución explícita en cada texto.
      </p>
      <p>
        El código fuente del sitio, el diseño visual y los textos editoriales
        propios son del titular y se ofrecen bajo los términos que decida
        publicar en cada momento.
      </p>

      {/* Ancla citada como licencia por el Dataset de los estudios sin
          descargas propias (app/estudios/[slug]/page.tsx). No cambiar el id. */}
      <h2 id="datos-estudios">Datos de los estudios</h2>
      <p>
        Los estudios de Entre Interiores combinan material propio con datos de
        terceros, y cada parte tiene sus condiciones:
      </p>
      <ul>
        <li>
          Lo propio (la selección y la redacción de los acontecimientos, su
          clasificación y la forma de presentarlos) puede citarse y
          reutilizarse indicando la fuente: &quot;Entre Interiores
          (entreinteriores.com)&quot;, con enlace a la página del estudio.
        </li>
        <li>
          Los ficheros que se publican para descargar llevan su propia
          licencia, indicada junto a cada uno.
        </li>
        <li>
          Los conciertos que proceden de setlist.fm se muestran con su
          atribución y se rigen por las condiciones de setlist.fm. No se
          redistribuyen.
        </li>
        <li>
          Los demás datos de terceros (MusicBrainz, Wikidata) se rigen por las
          condiciones de su fuente.
        </li>
        <li>
          Las fotografías tienen la licencia o los derechos que figuran en su
          crédito.
        </li>
      </ul>

      <h2>6. Disponibilidad y modificaciones</h2>
      <p>
        El servicio se ofrece &quot;tal cual&quot;. Podemos pausarlo,
        modificarlo o cerrarlo sin previo aviso. Si decidimos cerrarlo, te
        avisaremos por email con un plazo razonable para que puedas exportar
        tus datos si lo necesitas.
      </p>

      <h2>7. Limitación de responsabilidad</h2>
      <p>
        El titular no se responsabiliza de daños derivados del uso del sitio,
        salvo dolo o negligencia grave. Las opiniones publicadas en los
        análisis fan son de sus autores y no necesariamente del titular.
      </p>

      <h2>8. Cambios en los términos</h2>
      <p>
        Podemos actualizar estos términos. Los cambios sustanciales se
        notifican por email a los usuarios registrados con al menos 15 días
        de antelación, durante los cuales puedes cancelar tu cuenta sin
        penalización si no estás de acuerdo.
      </p>

      <h2>9. Legislación aplicable y jurisdicción</h2>
      <p>
        Los presentes términos se rigen por la legislación española. En caso
        de litigio, las partes se someten a los juzgados y tribunales
        competentes según el domicilio del consumidor o del titular, a
        elección del consumidor.
      </p>

      <h2>Contacto</h2>
      <p>
        Para cualquier consulta sobre estos términos:{" "}
        <a href="mailto:manue@entreinteriores.com">manue@entreinteriores.com</a>.
      </p>
    </>
  );
}
