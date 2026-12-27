"use client";

import { useT } from "@/lib/i18n/context";

export default function NotFound() {
  const t = useT();
  return (
    <main className="max-w-[900px] mx-auto px-4 sm:px-6 py-16">
      <section className="card">
        <h1 className="text-heading font-semibold text-text-primary">{t("notFound.title")}</h1>
        <p className="text-body text-text-muted mt-2">{t("notFound.body")}</p>
      </section>
    </main>
  );
}
