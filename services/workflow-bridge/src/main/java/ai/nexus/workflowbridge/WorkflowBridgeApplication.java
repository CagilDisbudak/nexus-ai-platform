package ai.nexus.workflowbridge;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Flowable BPMN engine for NexusAI business processes (BPM-001, ADR-0036).
 *
 * <p>Business rules live in the control plane (which compiles and deploys BPMN) and in the Python workflow worker
 * (which executes external-worker tasks). This service runs the engine: timers, gateways, messages, call
 * activities, compensation, and persistence in its own PostgreSQL database.
 */
@SpringBootApplication
public class WorkflowBridgeApplication {

    public static void main(String[] args) {
        SpringApplication.run(WorkflowBridgeApplication.class, args);
    }
}
