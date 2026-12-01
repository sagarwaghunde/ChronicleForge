# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Vertex AI Memory Bank topic configuration for ChronicleForge."""

from __future__ import annotations

from typing import Any


def build_memory_bank_config() -> Any:
    """Builds the ReasoningEngineContextSpecMemoryBankConfig for Vertex AI Memory Bank.

    Declares both managed user preference topics and a custom Elderglen campaign
    chronicle topic so Memory Bank consolidates NPC grudges, player playstyles,
    and long-term story arcs across sessions.
    """
    from vertexai._genai.types import (
        ManagedTopicEnum,
    )
    from vertexai._genai.types import (
        MemoryBankCustomizationConfig as CustomizationConfig,
    )
    from vertexai._genai.types import (
        MemoryBankCustomizationConfigMemoryTopic as MemoryTopic,
    )
    from vertexai._genai.types import (
        MemoryBankCustomizationConfigMemoryTopicCustomMemoryTopic as CustomMemoryTopic,
    )
    from vertexai._genai.types import (
        MemoryBankCustomizationConfigMemoryTopicManagedMemoryTopic as ManagedMemoryTopic,
    )
    from vertexai._genai.types import (
        ReasoningEngineContextSpecMemoryBankConfig as MemoryBankConfig,
    )

    return MemoryBankConfig(
        customization_configs=[
            CustomizationConfig(
                memory_topics=[
                    MemoryTopic(
                        managed_memory_topic=ManagedMemoryTopic(
                            managed_topic_enum=ManagedTopicEnum.USER_PREFERENCES,
                        ),
                    ),
                    MemoryTopic(
                        managed_memory_topic=ManagedMemoryTopic(
                            managed_topic_enum=ManagedTopicEnum.EXPLICIT_INSTRUCTIONS,
                        ),
                    ),
                    MemoryTopic(
                        custom_memory_topic=CustomMemoryTopic(
                            label="ELDERGLEN_CAMPAIGN_ARCS",
                            description=(
                                "NPC relationships, faction grudges, party promises, "
                                "and major story milestones in Elderglen (PII-free)."
                            ),
                        ),
                    ),
                ],
            ),
        ],
    )
