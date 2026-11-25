from kg.construction.domain.critique import critique_for
from kg.construction.domain.ports import Critic, Generator
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared import settings
from kg.shared.errors import Rejected


def run_regression(uow: ConstructionUnitOfWork, graph, intake, generator: Generator, critic: Critic,
                   number: int) -> None:
    """C18 (P12). The same sample of agent-verified nodes (A16) is redrafted under the Active and the Candidate
    prompt and verified with the acceptance rule; scorer down → raises → stays Candidate and is retried."""
    with uow:
        prompt = uow.prompt.get()
    candidate = prompt.candidate
    if candidate is None or candidate.number != number:
        raise Rejected("no candidate")
    sample = graph.sample_agent_verified(settings.REGRESSION_SAMPLE)  # fewer than 20 → all; 0 → activate
    rates = {}
    if sample:
        for label, version in (("active", prompt.active), ("candidate", candidate)):
            passed = sum(_passes(generator, critic, intake, version.text, node) for node in sample)
            rates[label] = 100.0 * passed / len(sample)
    with uow:
        prompt = uow.prompt.get()
        prompt.resolve_regression(number, rates.get("active"), rates.get("candidate"), len(sample))
        uow.prompt.save(prompt)


def _passes(generator: Generator, critic: Critic, intake, system_prompt: str, node: dict) -> bool:
    source = node["provenance"][0]
    ids = [p["passage_id"] for p in node["provenance"]
           if (p["document_id"], p["version"]) == (source["document_id"], source["version"])]
    passages = intake.passages(source["document_id"], source["version"], ids)
    candidate = generator.regenerate(system_prompt, node["name"], passages)
    verification = critic.verify_node(candidate, source["document_id"], source["version"])
    return critique_for(candidate.get("facts", []), verification) is None
