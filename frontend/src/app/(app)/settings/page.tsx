"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type RegistryModel } from "@/lib/api";
import { PageShell } from "@/components/Section";
import { ModelsSection } from "@/components/settings/ModelsSection";
import { OrchestrationSection } from "@/components/settings/OrchestrationSection";
import { KeysSection } from "@/components/settings/KeysSection";
import { UsageSection } from "@/components/settings/UsageSection";
import { Notice } from "@/components/ui";

export default function SettingsPage() {
  const [models, setModels] = useState<RegistryModel[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api<RegistryModel[]>("/models").then(setModels).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  return (
    <PageShell title="Settings and API keys" intro="Add your own API keys, set verified prices, and decide how the orchestrator uses each model.">
      {error && <Notice tone="err">{error}</Notice>}
      <KeysSection onModelsChanged={load} />
      <ModelsSection models={models} onChanged={load} />
      <OrchestrationSection models={models} />
      <UsageSection />
    </PageShell>
  );
}
