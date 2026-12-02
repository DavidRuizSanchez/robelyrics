"use client";

import type { ReactNode } from "react";
import { trackFeature } from "@/lib/analytics";
import { KOFI_URL } from "@/lib/apoyo";

// Enlace a Ko-fi que cuenta el clic en GA4 (`apoyo_click`, con dónde estaba el botón).
// Sin `noreferrer`, para que Ko-fi vea que la visita llega desde la web.
export default function KofiLink({
  ubicacion,
  className,
  children,
}: {
  ubicacion: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <a
      href={KOFI_URL}
      target="_blank"
      rel="noopener"
      data-cursor="hover"
      className={className}
      onClick={() => trackFeature("apoyo_click", { ubicacion })}
    >
      {children}
    </a>
  );
}
