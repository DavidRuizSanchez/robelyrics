import LogoBomba from "@/components/LogoBomba";
import LoginForm from "./LoginForm";

// Google la rastrea (llega aquí desde cada URL de /biblioteca/*), pero no se indexa
// ninguna de sus variantes `?from=…`.
export const metadata = {
  robots: { index: false, follow: false },
};

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ from?: string; error?: string }>;
}) {
  const { from = "/biblioteca", error } = await searchParams;

  return (
    <main className="min-h-screen flex flex-col items-center justify-center px-6 py-10">
      <div className="mb-8 flex flex-col items-center gap-4">
        <LogoBomba size={200} priority />
        <p className="font-mono text-[12px] tracking-[2px] uppercase text-accent">
          Entre Interiores
        </p>
      </div>

      <LoginForm from={from} error={error} />
    </main>
  );
}
