"use client";

import { useState } from "react";
import { ExperimentForm } from "@/components/experiments/ExperimentForm";
import { ExperimentList } from "@/components/experiments/ExperimentList";
import { PageShell, Section } from "@/components/Section";

export default function ExperimentsPage() {
  const [key, setKey] = useState(0);
  return (
    <PageShell
      wide title="Experiments"
      intro="Run a strategy on a dataset, record every model call, and compare cost, accuracy and escalation. Nothing here is simulated: results come from real provider calls or from responses recorded earlier."
    >
      <Section title="New experiment"><ExperimentForm onCreated={() => setKey((k) => k + 1)} /></Section>
      <Section title="Runs"><ExperimentList refreshKey={key} /></Section>
    </PageShell>
  );
}
