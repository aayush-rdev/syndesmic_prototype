import streamlit as st
from main import (
    build_graph_with_cross_references,
    add_uploaded_documents_to_graph,
    trace_clause_blast_radius,
    generate_contract_impact_report,
)

st.set_page_config(
    page_title="Meridian Vendor & Policy Blast Radius",
    page_icon="🌿",
    layout="wide"
)

st.title("🌿 Internal Vendor & Policy Blast Radius Engine")
st.markdown(
    "Upload company vendor contracts or policies, select one that changed, and trace its "
    "**HIPAA regulatory anchor** to see **connected internal & vendor agreements** at risk."
)

# Build base graph once and store in session_state so uploaded docs persist during the session
if "base_graph" not in st.session_state:
    with st.spinner("Loading base compliance graph..."):
        st.session_state.base_graph = build_graph_with_cross_references()

# Sidebar: Interactive Document Upload + Internal Document Selector
st.sidebar.header("1. Upload Internal Documents")
uploaded_files = st.sidebar.file_uploader(
    "Add vendor contracts or policies",
    type=["pdf", "txt", "json"],
    accept_multiple_files=True
)

anchor_choice = st.sidebar.selectbox(
    "Anchor Link Mode for Uploads",
    options=["Auto-Detect", "164.502", "164.312"],
    index=0
)

# Clone base graph and apply any uploaded files
graph = st.session_state.base_graph.copy()
if uploaded_files:
    graph = add_uploaded_documents_to_graph(
        graph,
        uploaded_files,
        anchor_override=anchor_choice
    )

st.success(
    f"Active Graph Ready | Total Nodes: {graph.number_of_nodes()} | Total Edges: {graph.number_of_edges()}"
)

# Collect all internal vendor/policy nodes (dynamic_internal) for the sidebar dropdown
internal_nodes = sorted([
    node for node, data in graph.nodes(data=True)
    if data.get("layer") == "dynamic_internal"
])

st.sidebar.header("2. Select Changed Document")

if not internal_nodes:
    st.sidebar.warning("No internal documents found. Upload a file above to get started.")
    st.stop()

default_doc = (
    "05_MHT_AI_Governance_Policy"
    if "05_MHT_AI_Governance_Policy" in internal_nodes
    else internal_nodes[0]
)
selected_doc = st.sidebar.selectbox(
    "Which internal document or vendor contract changed?",
    options=internal_nodes,
    index=internal_nodes.index(default_doc),
    format_func=lambda n: graph.nodes[n].get("title", n)
)

custom_change_note = st.sidebar.text_area(
    "Optional: Describe or paste the clause change",
    placeholder="e.g., Updated Section 5.1 to allow sending de-identified clinical notes to external LLM API..."
)

run_analysis = st.sidebar.button("Trace Blast Radius", type="primary")

if run_analysis:
    st.markdown("---")
    result = trace_clause_blast_radius(
        graph,
        changed_node=selected_doc,
        custom_change_note=custom_change_note
    )

    if "error" in result:
        st.error(result["error"])
    else:
        anchors = result["anchors"]
        siblings = result["sibling_impacts"]

        st.header(f"Blast Radius for: {graph.nodes[selected_doc].get('title', selected_doc)}")

        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Changed Document", selected_doc)
        with col2:
            st.metric("Shared HIPAA Anchor(s)", len(anchors))
        with col3:
            st.metric("Connected Agreements / Docs", len(siblings))

        # Show HIPAA Anchor(s)
        st.subheader("⚓ Shared HIPAA Anchor(s)")
        if anchors:
            for a in anchors:
                st.info(
                    f"**§ {a['anchor_id']}** — {a['heading']}  \n"
                    f"*Link relation:* `{a['relation']}` | *Clause:* `{a['clause']}`"
                )
        else:
            st.warning("This document is not linked to a HIPAA anchor node yet.")

        # Show Connected Sibling Internal / Vendor Documents
        st.subheader("🌱 Connected Internal & Vendor Agreements (Potential Blast Radius)")
        if siblings:
            for sib in siblings:
                st.warning(
                    f"**{sib['title']}** (`{sib['node_id']}`)  \n"
                    f"*Shared Anchor:* `§ {sib['shared_anchor']}` | *Relation:* `{sib['relation']}` | *Clause:* `{sib['clause']}`"
                )
        else:
            st.write("No other internal or vendor agreements share this exact HIPAA anchor yet.")

        # Generate and display AI Impact Report
        with st.spinner("Generating contract & compliance impact report..."):
            report = generate_contract_impact_report(result)

        st.subheader("📋 AI Impact Report")
        st.markdown(report)
