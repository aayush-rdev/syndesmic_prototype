import json
import os
import re
from io import BytesIO
from pathlib import Path

import matplotlib.pyplot as plt
import networkx as nx
from openai import OpenAI
from pypdf import PdfReader


# Initialize the Groq client
def get_groq_client(api_key: str | None = None):
    fallback_key = "FREE_GROQ_KEY"
    resolved_key = api_key or os.getenv("GROQ_API_KEY") or fallback_key

    if not resolved_key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured. Paste your key into get_groq_client() or set the GROQ_API_KEY environment variable."
        )

    return OpenAI(
        base_url="https://api.groq.com/openai/v1",
        api_key=resolved_key,
    )


CHUNKS_FILE = Path("outputs/regulation_chunks.json")
STATE_JSON_FILE = Path("outputs/washington_mhmda_chunks.json")
INTERNAL_DOCS_DIR = Path("Meridian_Internal_Docs")


def integrate_layer_from_json(graph, json_path, layer_name="tier_2_state"):
    """
    Loads a pre-parsed and chunked JSON file and integrates it
    into the existing NetworkX compliance graph.
    """
    json_path_obj = Path(json_path)
    if json_path_obj.exists():
        with open(json_path_obj, "r", encoding="utf-8") as f:
            data = json.load(f)

            for chunk in data.get("chunks", []):
                node_id = str(chunk.get("id", ""))
                if node_id:
                    graph.add_node(
                        node_id,
                        layer=layer_name,
                        title=chunk.get("title", "Regulation Clause"),
                        text=chunk.get("text", ""),
                    )

                    if "050" in node_id or "Security" in chunk.get("title", ""):
                        if "164.312" in graph:
                            graph.add_edge(
                                node_id, "164.312", relation="extends_technical_safeguards"
                            )
                    else:
                        if "164.502" in graph:
                            graph.add_edge(
                                node_id, "164.502", relation="extends_privacy_rules"
                            )

        print(f"[+] Integrated {layer_name} layer from {json_path} successfully!")
    else:
        print(f"[!] Warning: JSON file not found at {json_path}")

    return graph


def _extract_uploaded_text(uploaded_file) -> str:
    """Extracts readable text from a Streamlit UploadedFile (PDF, TXT, or JSON)."""
    name = uploaded_file.name.lower()
    raw_bytes = uploaded_file.getvalue()

    if name.endswith(".pdf"):
        reader = PdfReader(BytesIO(raw_bytes))
        pages_text = []
        for page in reader.pages:
            extracted = page.extract_text()
            if extracted:
                pages_text.append(extracted)
        return "\n".join(pages_text)

    if name.endswith(".json"):
        decoded = raw_bytes.decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(decoded)
            return json.dumps(parsed, indent=2)
        except json.JSONDecodeError:
            return decoded

    return raw_bytes.decode("utf-8", errors="ignore")


def _infer_hipaa_anchor(text: str, fallback: str = "164.502") -> str:
    """Simple keyword heuristic to route an uploaded doc to 164.312 or 164.502."""
    lowered = text.lower()
    security_keywords = [
        "encryption",
        "encrypt",
        "mfa",
        "multi-factor",
        "authentication",
        "access control",
        "audit log",
        "firewall",
        "tablet",
        "device security",
        "technical safeguard",
    ]
    if any(kw in lowered for kw in security_keywords):
        return "164.312"
    return fallback


def add_uploaded_documents_to_graph(
    G: nx.DiGraph,
    uploaded_files,
    anchor_override: str = "Auto-Detect",
    relation: str = "uploaded_vendor_agreement",
    clause: str = "Uploaded Clause / Section",
) -> nx.DiGraph:
    """
    Adds user-uploaded files as dynamic_internal nodes and links each
    to a HIPAA anchor node so they appear in the sidebar and blast radius.
    """
    if not uploaded_files:
        return G

    for up_file in uploaded_files:
        text = _extract_uploaded_text(up_file)
        base_id = Path(up_file.name).stem.replace(" ", "_")
        node_id = base_id

        counter = 2
        while node_id in G and G.nodes[node_id].get("filename") != up_file.name:
            node_id = f"{base_id}_{counter}"
            counter += 1

        G.add_node(
            node_id,
            layer="dynamic_internal",
            filename=up_file.name,
            title=up_file.name,
            text=text,
            uploaded=True,
        )

        chosen_anchor = (
            _infer_hipaa_anchor(text, fallback="164.502")
            if anchor_override == "Auto-Detect"
            else anchor_override
        )

        if chosen_anchor in G and not G.has_edge(node_id, chosen_anchor):
            G.add_edge(node_id, chosen_anchor, relation=relation, clause=clause)

    return G


def build_graph_with_cross_references():
    if not CHUNKS_FILE.exists():
        raise FileNotFoundError(f"Could not find {CHUNKS_FILE}. Run your chunker first!")

    print(f"Loading chunks from {CHUNKS_FILE}...")
    with open(CHUNKS_FILE, "r", encoding="utf-8") as f:
        chunks = json.load(f)

    G = nx.DiGraph()

    # 1. Add all nodes and hierarchical (parent-child) edges
    for chunk in chunks:
        provision_id = chunk["provision_id"]
        parent_id = chunk["parent_id"]

        G.add_node(
            provision_id,
            section=chunk["section"],
            level=chunk["level"],
            node_type=chunk["node_type"],
            heading=chunk.get("heading", ""),
            text=chunk["text"],
            layer="static_anchor",
        )

        if parent_id:
            G.add_edge(parent_id, provision_id, relation="hierarchical")

    # 2. Extract Cross-References (Scan text for mentions of other 164.xxx sections)
    cross_ref_pattern = re.compile(r"\b164\.(\d{3})\b")
    cross_edge_count = 0

    for chunk in chunks:
        source_id = chunk["provision_id"]
        text = chunk["text"]

        found_sections = set(cross_ref_pattern.findall(text))

        for match in found_sections:
            target_section = f"164.{match}"
            if target_section in G and target_section != chunk["section"]:
                if not G.has_edge(source_id, target_section):
                    G.add_edge(source_id, target_section, relation="cross_reference")
                    cross_edge_count += 1

    print(
        f"Base HIPAA Graph Built: {G.number_of_nodes()} Nodes, {G.number_of_edges()} Edges."
    )

    # 3. Integrate Tier 2 State Laws from JSON
    if STATE_JSON_FILE.exists():
        G = integrate_layer_from_json(G, STATE_JSON_FILE, layer_name="tier_2_state")

    # 4. Integrate Tier 3 Internal PDFs from Meridian Docs Folder
    if INTERNAL_DOCS_DIR.exists():
        document_mappings = {
            "01_MHT_Customer_BAA.pdf": {
                "anchor": "164.502",
                "relation": "violates_secondary_use_limit",
                "clause": "Section 4.2 (AI Training)",
            },
            "02_MHT_PHI_Handling_SOP.pdf": {
                "anchor": "164.312",
                "relation": "violates_encryption_mandate",
                "clause": "Section 3.4 (Tablet Caching)",
            },
            "03_MHT_Security_Policy.pdf": {
                "anchor": "164.312",
                "relation": "violates_authentication_safeguard",
                "clause": "Section 2.1 (MFA Rules)",
            },
            "04_MHT_Cloud_Subcontractor_Agreement.pdf": {
                "anchor": "164.502",
                "relation": "violates_chain_of_trust",
                "clause": "Section 8.1 (Subprocessors)",
            },
            "05_MHT_AI_Governance_Policy.pdf": {
                "anchor": "164.502",
                "relation": "violates_minimum_necessary",
                "clause": "Section 5.1 (LLM Prompts)",
            },
        }
        for filename, meta in document_mappings.items():
            file_path = INTERNAL_DOCS_DIR / filename
            if file_path.exists():
                reader = PdfReader(str(file_path))
                full_text = ""
                for page in reader.pages:
                    extracted = page.extract_text()
                    if extracted:
                        full_text += extracted + "\n"

                node_id = filename.replace(".pdf", "")
                G.add_node(
                    node_id,
                    layer="dynamic_internal",
                    filename=filename,
                    text=full_text,
                    title=filename,
                )
                target_anchor = meta["anchor"]
                if target_anchor in G:
                    G.add_edge(
                        node_id,
                        target_anchor,
                        relation=meta["relation"],
                        clause=meta["clause"],
                    )
                    print(
                        f"[+] Successfully mapped internal doc '{node_id}' -> HIPAA § {target_anchor}"
                    )

    print("\nFinal Unified Graph Built Successfully!")
    print(f"Total Nodes: {G.number_of_nodes()}")
    print(f"Total Edges: {G.number_of_edges()}")

    return G


def trace_clause_blast_radius(G, changed_node: str, custom_change_note: str = ""):
    """
    Traces: Changed Internal Doc/Clause -> HIPAA Anchor(s) -> Connected Sibling Agreements/Clauses.
    """
    if changed_node not in G:
        return {"error": f"Node '{changed_node}' not found in graph."}

    source_data = G.nodes[changed_node]
    source_text = (
        custom_change_note.strip()
        if custom_change_note.strip()
        else source_data.get("text", "")
    )

    anchors = []
    for target in G.successors(changed_node):
        target_data = G.nodes[target]
        if target_data.get("layer") == "static_anchor":
            edge_data = G.get_edge_data(changed_node, target) or {}
            anchors.append(
                {
                    "anchor_id": target,
                    "heading": target_data.get("heading", target_data.get("title", target)),
                    "relation": edge_data.get("relation", "N/A"),
                    "clause": edge_data.get("clause", source_data.get("section", "N/A")),
                    "text": target_data.get("text", ""),
                }
            )

    sibling_impacts = []
    seen_siblings = set()

    for anchor in anchors:
        anchor_id = anchor["anchor_id"]
        for pred in G.predecessors(anchor_id):
            if pred == changed_node or pred in seen_siblings:
                continue
            pred_data = G.nodes[pred]
            if pred_data.get("layer") == "dynamic_internal":
                seen_siblings.add(pred)
                edge_data = G.get_edge_data(pred, anchor_id) or {}
                sibling_impacts.append(
                    {
                        "node_id": pred,
                        "layer": pred_data.get("layer", "dynamic_internal"),
                        "title": pred_data.get("title", pred_data.get("filename", pred)),
                        "shared_anchor": anchor_id,
                        "relation": edge_data.get("relation", "N/A"),
                        "clause": edge_data.get("clause", pred_data.get("section", "N/A")),
                        "text": pred_data.get("text", ""),
                    }
                )

    context_chunks = [
        {
            "provision_id": changed_node,
            "section": source_data.get("section", changed_node),
            "heading": f"[CHANGED INTERNAL DOC] {source_data.get('title', changed_node)}",
            "distance_from_change": 0,
            "text": source_text,
        }
    ]

    for a in anchors:
        context_chunks.append(
            {
                "provision_id": a["anchor_id"],
                "section": a["anchor_id"],
                "heading": f"[SHARED HIPAA ANCHOR] {a['heading']} (Edge: {a['relation']}, Clause: {a['clause']})",
                "distance_from_change": 1,
                "text": a["text"],
            }
        )

    for s in sibling_impacts:
        context_chunks.append(
            {
                "provision_id": s["node_id"],
                "section": s["clause"],
                "heading": f"[CONNECTED VENDOR/INTERNAL DOC via {s['shared_anchor']}] {s['title']} (Relation: {s['relation']})",
                "distance_from_change": 2,
                "text": s["text"],
            }
        )

    return {
        "changed_node": changed_node,
        "anchors": anchors,
        "sibling_impacts": sibling_impacts,
        "context_chunks": context_chunks,
    }


def generate_contract_impact_report(blast_result: dict, api_key: str | None = None):
    """
    Generates an impact report when an internal vendor contract or policy changes,
    explaining the shared HIPAA anchor and connected internal/vendor agreements.
    """
    changed_node = blast_result["changed_node"]
    context_text = ""
    for chunk in blast_result["context_chunks"]:
        prov_id = chunk.get("provision_id", "N/A")
        heading = chunk.get("heading", "N/A")
        snippet = (chunk.get("text") or "")[:2500]
        context_text += f"\n--- [{prov_id}] {heading} ---\n{snippet}\n"

    prompt = f"""
    You are a healthcare compliance and contract risk assistant for a healthtech startup.
    An internal vendor agreement or company policy changed: {changed_node}.

    Below is the graph traversal context showing the changed internal document, its shared HIPAA regulatory anchor(s),
    and other connected internal/vendor agreements tied to that same HIPAA anchor:

    {context_text}

    Provide a clear, practical compliance impact report with:
1. **What Changed & Why It Matters:** Plain-English summary of the change and its regulatory anchor.
2. **Connected Vendor & Internal Agreements at Risk:** Which sibling documents share the anchor and could conflict or fall out of sync.
3. **Next Steps for the Startup Team:** Concrete action items to review or update before ship/enterprise review.
    """
    client = get_groq_client(api_key=api_key)
    response = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {
                "role": "system",
                "content": "You are a clear, practical healthcare compliance and contract risk assistant.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
    )

    return response.choices[0].message.content


def generate_compliance_report(
    changed_section: str, retrieved_chunks: list[dict], api_key: str | None = None
):
    """
    Takes the GraphRAG retrieved chunks and passes them to an LLM
    to generate an actionable compliance impact analysis for legal teams.
    """
    context_text = ""
    for chunk in retrieved_chunks:
        prov_id = chunk.get("provision_id", chunk.get("id", "N/A"))
        heading = chunk.get("heading", chunk.get("title", "N/A"))
        context_text += f"\n--- [Provision ID: {prov_id}] Heading: {heading} ---\n"
        context_text += f"{chunk['text']}\n"

    prompt = f"""
    You are an expert healthcare compliance legal assistant. 
    A rule change or update has occurred in HIPAA regulation section: {changed_section}.

    Based on our document graph traversal, the following clauses, subsections, and cross-referenced sections are structurally connected and likely affected:

    {context_text}

    Please provide a concise compliance impact report for our organization that includes:
1. **Summary of Change Impact:** Explain what the update means in plain English.
2. **Affected Provisions:** List which specific connected provisions need review.
3. **Action Items:** Bullet points of what compliance or legal teams need to check or update in our tech contracts/policies.

    Cite the specific provision IDs in your response.
    """

    print("\nSending context to LLM for legal explanation...")
    client = get_groq_client(api_key=api_key)

    response = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {
                "role": "system",
                "content": "You are a precise, reliable legal compliance assistant.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
    )

    return response.choices[0].message.content


def graph_rag_retrieve(
    G, changed_section: str, radius: int = 1, include_predecessors: bool = False
):
    """
    GraphRAG Retrieval Engine:
    Given a changed section, finds the section root, its immediate neighborhood
    (subsections and cross-referenced clauses), and pulls their text context.
    Set `include_predecessors=True` to also pull incoming state/internal nodes.
    """
    if changed_section not in G:
        return f"Section {changed_section} not found in graph."

    print(f"\n--- GraphRAG Triggered for Rule Change in: {changed_section} ---")

    subgraph_nodes = nx.single_source_shortest_path_length(
        G, changed_section, cutoff=radius
    )
    if include_predecessors:
        incoming_nodes = nx.single_source_shortest_path_length(
            G.reverse(copy=False), changed_section, cutoff=radius
        )
        for node_id, dist in incoming_nodes.items():
            if node_id not in subgraph_nodes or dist < subgraph_nodes[node_id]:
                subgraph_nodes[node_id] = dist

    retrieved_context = []

    for node_id in subgraph_nodes:
        node_data = G.nodes[node_id]
        path_length = subgraph_nodes[node_id]

        retrieved_context.append(
            {
                "provision_id": node_id,
                "section": node_data.get("section", node_id),
                "heading": node_data.get("heading", node_data.get("title", "")),
                "distance_from_change": path_length,
                "text": node_data.get("text", ""),
            }
        )

    print(
        f"Retrieved {len(retrieved_context)} connected clauses/chunks for LLM context."
    )
    return retrieved_context


def plot_unified_three_tier_graph(G):
    """
    Visualizes the entire multi-tier compliance graph with distinct colors
    for Tier 1 (HIPAA Anchors), Tier 2 (State Laws), and Tier 3 (Internal Docs).
    """
    plt.figure(figsize=(14, 10))
    pos = nx.spring_layout(G, seed=42, k=0.25)

    node_colors = []
    for node in G.nodes():
        layer = G.nodes[node].get("layer", "static_anchor")
        if layer == "static_anchor":
            node_colors.append("orange")
        elif layer == "tier_2_state":
            node_colors.append("mediumseagreen")
        else:
            node_colors.append("skyblue")

    nx.draw_networkx_nodes(
        G, pos, node_size=600, node_color=node_colors, alpha=0.9
    )
    nx.draw_networkx_edges(
        G, pos, width=1.0, alpha=0.4, edge_color="gray", arrows=True, arrowsize=10
    )
    labels = {node: node for node in G.nodes()}
    nx.draw_networkx_labels(G, pos, labels=labels, font_size=7, font_weight="bold")

    plt.title(
        "Unified Three-Tier Compliance Knowledge Graph\n"
        "(Orange: Tier 1 HIPAA | Green: Tier 2 State Law | Blue: Tier 3 Internal Docs)",
        fontsize=13,
        fontweight="bold",
    )
    plt.axis("off")
    plt.tight_layout()

    output_image = Path("outputs/three_tier_graph_map.png")
    output_image.parent.mkdir(exist_ok=True)
    plt.savefig(output_image, dpi=300, bbox_inches="tight")
    print(f"\nUnified three-tier visual map saved to: {output_image}")

    plt.show()


def plot_clean_presentation_graph(G):
    """
    Creates a clean, layered presentation graph showing ONLY the active
    Tier 1 HIPAA anchors, Tier 2 State Laws, and Tier 3 Internal Docs.
    """
    active_nodes = set()
    for node, data in G.nodes(data=True):
        layer = data.get("layer", "static_anchor")
        if layer in ["tier_2_state", "dynamic_internal"]:
            active_nodes.add(node)
            active_nodes.update(G.successors(node))

    subG = G.subgraph(active_nodes).copy()

    for node in subG.nodes():
        layer = subG.nodes[node].get("layer", "static_anchor")
        if layer == "static_anchor":
            subG.nodes[node]["subset"] = 0
        elif layer == "tier_2_state":
            subG.nodes[node]["subset"] = 1
        else:
            subG.nodes[node]["subset"] = 2

    pos = nx.multipartite_layout(subG, subset_key="subset", align="horizontal")

    plt.figure(figsize=(14, 8))

    node_colors = []
    for node in subG.nodes():
        layer = subG.nodes[node].get("layer", "static_anchor")
        if layer == "static_anchor":
            node_colors.append("#FF9F1C")
        elif layer == "tier_2_state":
            node_colors.append("#2EC4B6")
        else:
            node_colors.append("#3A86FF")

    nx.draw_networkx_nodes(
        subG,
        pos,
        node_size=2200,
        node_color=node_colors,
        edgecolors="black",
        linewidths=1.5,
    )
    nx.draw_networkx_edges(
        subG,
        pos,
        width=2.0,
        alpha=0.7,
        edge_color="#555555",
        arrows=True,
        arrowsize=20,
        connectionstyle="arc3,rad=0.1",
    )

    clean_labels = {node: node.replace("_", "\n") for node in subG.nodes()}
    nx.draw_networkx_labels(
        subG, pos, labels=clean_labels, font_size=8, font_weight="bold"
    )

    plt.title(
        "Three-Tier Compliance Architecture (Active Bridges)\n"
        "Top: Federal HIPAA Anchors | Middle: WA State MHMDA | Bottom: Internal Meridian Docs",
        fontsize=13,
        fontweight="bold",
        pad=20,
    )
    plt.axis("off")
    plt.tight_layout()

    output_image = Path("outputs/clean_three_tier_presentation.png")
    output_image.parent.mkdir(exist_ok=True)
    plt.savefig(output_image, dpi=300, bbox_inches="tight")
    print(f"\nClean presentation graph saved to: {output_image}")

    plt.show()


if __name__ == "__main__":
    graph = build_graph_with_cross_references()
    result = trace_clause_blast_radius(graph, "05_MHT_AI_Governance_Policy")
    print("\n=== CLAUSE -> ANCHOR -> SIBLING BLAST RADIUS ===")
    print("Changed:", result["changed_node"])
    print("Anchors:", [a["anchor_id"] for a in result["anchors"]])
    for sib in result["sibling_impacts"]:
        print(
            f"  -> Impacted: {sib['node_id']} | Anchor: {sib['shared_anchor']} | Relation: {sib['relation']}"
        )
