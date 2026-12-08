# Load testing

**Status: not measured.** On 2026-12-08 the user deferred load testing in favor of release. No load test numbers are
published, and none should be quoted from this repository.

## Scenario

`tests/load/locustfile.py` simulates signed-in users. Each user:
- lists workspaces (control plane);
- reads the audit log (control plane);
- sends chat completions to the simulated provider (LLM gateway).

The provider is the deterministic one, so the test measures the platform rather than a model.

## Run

Start the core stack with `make up`, then run:

```sh
uvx --from locust==2.48.0 locust -f tests/load/locustfile.py --host http://localhost:8300 \
  --headless -u 50 -r 10 -t 60s --csv tests/load/results/run
```

Registration is rate limited (`NEXUS_THROTTLE_REGISTER`, 60 per hour), and so is login. For runs with more than a few
dozen users, raise both limits in `.env`, or reuse accounts.

## Reporting results

Report the following with the numbers:
- the hardware and the Docker VM memory;
- the Compose profile;
- the number of users and the spawn rate;
- the duration;
- the p50, p95, and p99 latency, requests per second, and failures per endpoint.

`tests/load/results/` is ignored by Git.
