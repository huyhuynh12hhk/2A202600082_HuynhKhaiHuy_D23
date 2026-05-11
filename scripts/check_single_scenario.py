from langgraph_agent_lab.graph import build_graph
from langgraph_agent_lab.state import initial_state, Scenario, Route

scenario = Scenario(id='S04_risky', query='Refund this customer and send confirmation email', expected_route=Route.RISKY, requires_approval=True)
state = initial_state(scenario)
graph = build_graph()
result = graph.invoke(state, config={'configurable': {'thread_id': state['thread_id']}})

print('Route:  ', result['route'])
print('Answer: ', result['final_answer'])
print('Approval:', result['approval'])
print('Events: ')
for e in result['events']:
    print(' ', e['node'], '->', e['event_type'])