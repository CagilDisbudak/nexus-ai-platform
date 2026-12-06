"""NexusAI LLM gateway."""

import os

# LiteLLM downloads its model cost map from the internet at import time unless this is set; a self-hosted
# gateway must not make uncontrolled outbound calls, so the bundled map is always used.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

__version__ = "0.1.0"
