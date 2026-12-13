"""Repeatable evaluation for the five mandatory scenario classes."""
from . import engine
def run():
    cases=['The collection dashboard is showing incorrect numbers.','We need AI to improve agent productivity.','The system is not allowing agents to call customers after 7 PM. Please fix this.']
    outcomes=[]
    for text in cases:
        r=engine.create_request(text)
        while r['next_question']: r=engine.answer(r['id'],'fixture response')
        r=engine.investigate(r['id']); outcomes.append({'input':text,'status':r['status'],'evidence':len(r['evidence'])})
    product=engine.create_request('We need AI to improve agent productivity.')
    product=engine.add_conflict(product['id'],'Always show full customer history','Never expose customer history')
    bug=engine.create_request('The collection dashboard is showing incorrect numbers.')
    while bug['next_question']: bug=engine.answer(bug['id'],'fixture response')
    bug=engine.investigate(bug['id']); bug=engine.approve(bug['id']); bug=engine.apply_patch(bug['id'],bug['approvals'][0]['id'],True)
    outcomes += [{'scenario':'contradictory requirements','status':product['status']},{'scenario':'failed patch','status':bug['status']}]
    return outcomes
if __name__=='__main__':
    import json; print(json.dumps(run(),indent=2))
