from langgraph_agent_lab.graph import build_graph
from langgraph_agent_lab.state import initial_state, Scenario, Route

scenario = Scenario(id='S05_error', query='Timeout failure while processing request', expected_route=Route.ERROR, max_attempts=3)
state = initial_state(scenario)
graph = build_graph()
result = graph.invoke(state, config={'configurable': {'thread_id': state['thread_id']}})

print('Attempt:', result['attempt'])
print('Errors: ', result['errors'])
print('Nodes visited:')
for e in result['events']:
    print(' ', e['node'], '->', e['message'])