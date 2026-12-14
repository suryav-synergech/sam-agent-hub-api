"""LLM provider layer.

Skills and agents live in the content directory and are provider-neutral. Everything that is
specific to one LLM vendor lives behind `LLMProvider` in its own module:

  agent_spec.py          reads an agent YAML into a neutral AgentSpec (skills listed by name)
  skill_toolkit.py       neutral list_skills / load_skill / read_skill_file tools over the registry
  base.py                LLMProvider interface, ToolLoopProvider (generic tool-calling loop)
  anthropic_provider.py  Anthropic: uploads skills to the Skills API, runs a Managed Agent
  factory.py             picks the provider from settings (LLM_PROVIDER)

To support another vendor, subclass ToolLoopProvider, implement `complete()`, register it in
factory.py and set LLM_PROVIDER. The pipeline, the skills directory and the agent YAML do not change.
"""
