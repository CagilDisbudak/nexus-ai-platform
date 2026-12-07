/**
 * Read-only BPMN diagram of a published version (bpmn-js NavigatedViewer, loaded on demand). The generated XML
 * has no diagram interchange (DI) section, so the viewer lays nothing out by itself: when DI is missing, the
 * XML is shown instead of an empty canvas. Completed and active elements are marked during runs.
 * bpmn-js is distributed under the bpmn.io license, which requires its watermark to stay visible.
 */
import "bpmn-js/dist/assets/diagram-js.css";
import "bpmn-js/dist/assets/bpmn-js.css";

import { useEffect, useRef, useState } from "react";

import type { Activity } from "@/lib/api/workflows";

export function BpmnViewer({ xml, activities }: { xml: string; activities?: Activity[] }) {
  const container = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const hasDiagram = xml.includes("bpmndi:BPMNDiagram") || xml.includes("<BPMNDiagram");

  useEffect(() => {
    if (!hasDiagram || !container.current) return;
    let destroyed = false;
    let viewer: { destroy: () => void } | null = null;
    void (async () => {
      const { default: NavigatedViewer } = await import("bpmn-js/lib/NavigatedViewer");
      if (destroyed || !container.current) return;
      const instance = new NavigatedViewer({ container: container.current });
      viewer = instance;
      try {
        await instance.importXML(xml);
        const canvas = instance.get<{
          zoom: (level: string) => void;
          addMarker: (id: string, cls: string) => void;
        }>("canvas");
        canvas.zoom("fit-viewport");
        for (const activity of activities ?? [])
          try {
            canvas.addMarker(activity.id, activity.ended_at ? "nexus-completed" : "nexus-active");
          } catch {
            // Elements without a shape (sequence flows) have no marker.
          }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "The diagram could not be drawn.");
      }
    })();
    return () => {
      destroyed = true;
      viewer?.destroy();
    };
  }, [xml, activities, hasDiagram]);

  if (!hasDiagram || error)
    return (
      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">
          {error ?? "This BPMN has no diagram layout; showing the deployed XML."}
        </p>
        <pre className="max-h-[560px] overflow-auto rounded-xl border bg-muted/40 p-3 font-mono text-xs">
          {xml}
        </pre>
      </div>
    );
  return <div ref={container} className="bpmn-viewer h-[560px] rounded-xl border bg-white" />;
}
