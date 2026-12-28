from math import sqrt,ceil,log,log1p,prod
from random import Random
from collections import Counter
from statistics import median

def wilson(x,n):
    p=x/n
    z=1.96
    return [100*(p+z*z/(2*n)+sign*z*sqrt((p*(1-p)+z*z/(4*n))/n))/(1+z*z/n) for sign in (-1,1)]


def band(rule,value):
    def compare(side):
        op=rule[side+'_when']
        limit=rule[side+'_boundary_pct']
        return {'<':value<limit,'>':value>limit,'<=':value<=limit,'>=':value>=limit}[op]
    return 'critical' if compare('red') else 'good' if compare('green') else 'watch'


def clustered(rows):
    totals=Counter(r['company'] for r in rows)
    hits=Counter(r['company'] for r in rows if r['success'])
    n=len(rows)
    if '' in totals or len(totals)<50 or len(hits)<10 or len(totals-hits)<10:
        return None
    if max(totals.values())>.1*n or n*n<30*sum(t*t for t in totals.values()):
        return None
    clusters=[(hits[k],totals[k]) for k in sorted(totals)]
    rng=Random(1729)
    samples=[]
    for _ in range(5000):
        draw=rng.choices(clusters,k=len(clusters))
        samples.append(100*sum(x for x,_ in draw)/sum(t for _,t in draw))
    samples.sort()
    return [samples[124],samples[4874]] if samples[124]<samples[4874] else None


def summarize(rule,rows,gaps,window,amount=None,detail=False):
    code=rule['id']
    eligible=[r for r in rows if r['status'] in ('converted','missed','late')]
    top,n=sum(bool(r['success']) for r in eligible),len(eligible)
    sample=n
    counts=dict(Counter(r['status'] for r in rows))
    if amount is not None:
        top,n=amount
    value=100*top/n if n and top is not None else None
    if code=='P6':
        durations=[r['days'] for r in eligible if r.get('days') is not None]
        sample=len(durations)
        value=median(durations) if durations else None
    status='unknown'
    confidence='descriptive'
    interval=None
    minimum=5 if rule['review']=='cost' else rule['minimum_denominator'] or 0
    if counts.get('unknown'):
        gaps.append('Missing outcome evidence')
    if not gaps and value is not None:
        if sample<minimum:
            status='small sample'
        elif rule['review']=='descriptive' or (window and rule['windows'] and window!=rule['windows'][0]):
            status='descriptive'
        else:
            status=band(rule,value)
        if sample>=minimum and amount is None and code!='P6' and rule['review']=='sample':
            units=[r['company'] for r in eligible]
            if len(set(units))==len(units) and all(units):
                interval=wilson(top,n)
            elif detail and sample<=10000:
                interval=clustered(eligible)
            if interval:
                confidence='supported' if status in ('good','critical') and all(band(rule,v)==status for v in interval) else 'provisional'
            else:
                confidence='descriptive · repeated or sparse observations'
    elif not rows and amount is None and not gaps:
        status='no entries'
    elif not gaps and counts.get('immature'):
        status='immature'
    return {**rule,'value':float(value) if value is not None else None,'top':top,'bottom':n,'sample':sample,'grade':status,'confidence':confidence,'interval':interval,'counts':counts,'gaps':gaps,'window':window}


def probability(ps):
    return 1-prod(1-p for p in ps)


def required(current,p,goal):
    if current>=goal:
        return 0
    if p==0:
        return None
    return 1 if p==1 else ceil((log(1-goal)-log1p(-current))/log1p(-p))


def holm(values):
    ordered=sorted(values,key=values.get)
    result={}
    last=0
    for i,key in enumerate(ordered):
        last=max(last,min(1,values[key]*(len(values)-i)))
        result[key]=last
    return result
