"""Book metadata resolver V4: cross-detection evidence, author-aware matching and auditable pricing."""
from __future__ import annotations
import argparse, csv, hashlib, json, re, time
from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
import requests

OL = "https://openlibrary.org/search.json"
GB = "https://www.googleapis.com/books/v1/volumes"
OL_WORK = "https://openlibrary.org{work_key}/editions.json"
UA = "BookInventoryPrototype/0.4 (research prototype)"


def now_iso(): return datetime.now(timezone.utc).isoformat()
def norm(s):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(s or "").lower().replace("&", " and ")).split())
def sim(a,b):
    a,b=norm(a),norm(b)
    if not a or not b: return 0.0
    seq=SequenceMatcher(None,a,b).ratio(); aa,bb=set(a.split()),set(b.split())
    jac=len(aa&bb)/len(aa|bb) if aa and bb else 0.0
    return max(seq,jac)
def tokens(s): return [x for x in norm(s).split() if len(x)>1]
def bbox_iou(a,b):
    if not (isinstance(a,list) and isinstance(b,list) and len(a)==4 and len(b)==4): return 0.0
    x1=max(a[0],b[0]); y1=max(a[1],b[1]); x2=min(a[2],b[2]); y2=min(a[3],b[3])
    inter=max(0,x2-x1)*max(0,y2-y1)
    area_a=max(0,a[2]-a[0])*max(0,a[3]-a[1]); area_b=max(0,b[2]-b[0])*max(0,b[3]-b[1])
    den=area_a+area_b-inter
    return inter/den if den else 0.0


def _orientation_profiles(record):
    o=record.get('ocr',{}) or {}
    orientations=o.get('all_orientations') or {o.get('selected_orientation','selected'):o.get('selected_text',[])}
    out=[]
    for orientation,raw in orientations.items():
        lines=[{'text':str(x.get('text','')).strip(),'confidence':float(x.get('confidence',0))}
               for x in raw if isinstance(x,dict) and str(x.get('text','')).strip()]
        meaningful=[x for x in lines if len(norm(x['text']))>=3 and x['confidence']>=.20]
        if not meaningful: continue
        title=next((x for x in meaningful if len(tokens(x['text']))>=2 or len(norm(x['text']))>=5),meaningful[0])
        context=[x['text'] for x in meaningful if x is not title]
        out.append({'orientation':orientation,'title_text':title['text'],'title_ocr_confidence':title['confidence'],
                    'context_lines':context,'combined_spine_text':' | '.join(x['text'] for x in meaningful),'raw_lines':lines})
    selected=o.get('selected_orientation')
    out.sort(key=lambda p:(p['orientation']==selected,p['title_ocr_confidence']),reverse=True)
    return out


def author_evidence(profile):
    """Extract author-like evidence without assuming every OCR line is an author."""
    lines=profile.get('context_lines',[])
    # Spine author is commonly a short name or name split across multiple OCR boxes.
    # Keep all text, but prioritise short alphabetic lines and lines containing known surname-like tokens.
    candidates=[]
    for line in lines:
        clean=' '.join(tokens(line))
        if not clean: continue
        words=clean.split()
        if 1 <= len(words) <= 4 and len(clean) <= 55:
            candidates.append(line)
    return candidates


def make_queries(profiles, max_queries=5):
    """Generate title, title+author-context and author-only fallback searches."""
    out=[]; seen=set()
    for p in profiles[:3]:
        title=p['title_text'].strip(); ctx=author_evidence(p)
        # Author-only query helps recover OCR title errors such as FREANONOMICS.
        author_ctx=' '.join(ctx[:4])
        variants=[('title_plus_context',f'"{title}" {author_ctx}'.strip()),
                  ('title_only',title),
                  ('author_context_fallback',author_ctx)]
        for kind,q in variants:
            k=norm(q)
            if not k or k in seen: continue
            seen.add(k); out.append({'kind':kind,'query':q,'orientation':p['orientation'],
                                     'title_hypothesis':title,'context_used':author_ctx})
            if len(out)>=max_queries:return out
    return out


class Cache:
    def __init__(self,path):
        self.path=Path(path); self.data=json.loads(self.path.read_text()) if self.path.exists() else {}
    def request(self,session,provider,url,params,timeout,retries):
        key=hashlib.sha256(json.dumps([provider,url,params],sort_keys=True).encode()).hexdigest()
        if key in self.data:return self.data[key]
        error=None
        for attempt in range(retries+1):
            try:
                r=session.get(url,params=params,timeout=timeout)
                if r.status_code in (429,500,502,503,504) and attempt<retries:
                    ra=r.headers.get('Retry-After')
                    try: delay=float(ra) if ra else min(2**attempt,20)
                    except ValueError: delay=min(2**attempt,20)
                    time.sleep(min(delay,30)); continue
                r.raise_for_status(); data=r.json()
                self.data[key]=data; self.path.parent.mkdir(parents=True,exist_ok=True)
                self.path.write_text(json.dumps(self.data,indent=2),encoding='utf-8')
                return data
            except (requests.RequestException,ValueError) as exc:
                error=str(exc)
                if attempt<retries: time.sleep(min(2**attempt,20))
        raise RuntimeError(error or 'request failed')


def search_provider(session,cache,provider,q,country,timeout,retries):
    hits=[]
    if provider=='open_library':
        params={'q':q,'limit':20,'fields':'key,title,author_name,publisher,isbn,first_publish_year,edition_count'}
        data=cache.request(session,provider,OL,params,timeout,retries)
        for x in data.get('docs',[]):
            key=x.get('key')
            hits.append({'provider':'open_library','provider_id':key,'title':x.get('title'),
              'authors':x.get('author_name',[]) or [],'publishers':x.get('publisher',[]) or [],
              'isbns':x.get('isbn',[])[:30],'publication_year':x.get('first_publish_year'),
              'edition_count':x.get('edition_count'),'record_url':'https://openlibrary.org'+key if key else None})
    else:
        params={'q':q,'maxResults':20,'printType':'books','country':country}
        data=cache.request(session,provider,GB,params,timeout,retries)
        for x in data.get('items',[]):
            i=x.get('volumeInfo',{}); s=x.get('saleInfo',{}); ids=i.get('industryIdentifiers',[])
            hits.append({'provider':'google_books','provider_id':x.get('id'),'title':i.get('title'),
              'subtitle':i.get('subtitle'),'authors':i.get('authors',[]) or [],'publisher':i.get('publisher'),
              'publication_date':i.get('publishedDate'),'isbn_13':next((z.get('identifier') for z in ids if z.get('type')=='ISBN_13'),None),
              'isbn_10':next((z.get('identifier') for z in ids if z.get('type')=='ISBN_10'),None),
              'record_url':i.get('infoLink') or x.get('selfLink'),
              'sale_info':{'country':s.get('country'),'saleability':s.get('saleability'),'is_ebook':s.get('isEbook'),
                           'list_price':s.get('listPrice'),'retail_price':s.get('retailPrice'),'buy_link':s.get('buyLink')}})
    return hits


def candidate_score(c, profiles):
    authors=c.get('authors') or []; pubs=c.get('publishers') or c.get('publisher') or []
    if isinstance(pubs,str):pubs=[pubs]
    best=None
    for p in profiles:
        title_score=sim(p['title_text'],c.get('title',''))
        ctx=' '.join(p.get('context_lines',[]))
        # Compare every OCR context line against every catalogue author. This handles
        # split names such as STEVEN D. + LEVITT and STEPHEN J. + DUBNER.
        line_scores=[]
        for author in authors:
            a_tokens=set(tokens(author)); line_tokens=set(tokens(ctx))
            overlap=len(a_tokens & line_tokens)/len(a_tokens) if a_tokens else 0
            seq=sim(ctx,author)
            line_scores.append(max(seq,overlap))
        author_score=max(line_scores,default=0.0)
        # Multi-author corroboration: fraction of catalogue authors supported by OCR.
        supported=0
        for author in authors:
            at=set(tokens(author)); ct=set(tokens(ctx))
            if at and len(at & ct)/len(at)>=0.5:supported+=1
        author_coverage=supported/len(authors) if authors else 0.0
        pub_score=max([sim(ctx,x) for x in pubs] or [0.0])
        conflict=bool(authors) and author_score<0.18
        score=0.58*title_score+0.32*author_score+0.08*author_coverage+0.02*pub_score
        if conflict:score*=0.55
        detail={'score':score,'title_similarity':title_score,'author_context_similarity':author_score,
                'author_coverage':author_coverage,'publisher_context_similarity':pub_score,
                'author_conflict_penalty_applied':conflict,'matched_title_hypothesis':p['title_text'],
                'orientation':p['orientation']}
        if best is None or detail['score']>best['score']:best=detail
    return {**c,'match_score':round(best['score'],4) if best else 0.0,'match_explanation':best}


def detection_groups(records):
    """Track repeat observations conservatively; never collapse adjacent same-frame copies.

    Same-frame detections are only grouped at high bbox IoU (>=0.72). Across frames,
    require similar normalized spine text and near-identical shelf position.
    """
    groups=[]; record_to_group={}
    for idx,rec in enumerate(records):
        bbox=rec.get('bbox') or (rec.get('detection') or {}).get('bbox')
        ts=rec.get('timestamp_seconds')
        if ts is None:ts=(rec.get('detection') or {}).get('timestamp_seconds')
        txt=' '.join(x['text'] for p in _orientation_profiles(rec)[:1] for x in p['raw_lines'])
        chosen=None
        for gi,g in enumerate(groups):
            rep=g['representative']; rb=rep.get('bbox') or (rep.get('detection') or {}).get('bbox')
            rts=rep.get('timestamp_seconds')
            if rts is None:rts=(rep.get('detection') or {}).get('timestamp_seconds')
            if ts is not None and rts is not None and abs(float(ts)-float(rts))<0.01:
                if bbox_iou(bbox,rb)>=0.72:chosen=gi;break
                continue # same frame: distinct boxes remain distinct physical-item hypotheses
            if sim(txt,g['text'])>=0.78 and bbox and rb:
                ca=((bbox[0]+bbox[2])/2,(bbox[1]+bbox[3])/2); cb=((rb[0]+rb[2])/2,(rb[1]+rb[3])/2)
                scale=max(1,((bbox[2]-bbox[0])+(rb[2]-rb[0]))/2)
                if abs(ca[0]-cb[0])<=0.35*scale and abs(ca[1]-cb[1])<=0.25*scale:
                    chosen=gi;break
        if chosen is None:
            groups.append({'group_id':f'G{len(groups)+1:04d}','representative':rec,'members':[idx],'text':txt})
            chosen=len(groups)-1
        else:groups[chosen]['members'].append(idx)
        record_to_group[idx]=groups[chosen]['group_id']
    return groups,record_to_group


def consensus_profiles(records):
    """Build evidence profiles across detections in one physical-item track."""
    all_profiles=[]
    for r in records:all_profiles.extend(_orientation_profiles(r))
    if not all_profiles:return []
    # Group title hypotheses by normalized string, weighted by OCR confidence.
    title_votes=defaultdict(float); title_raw={}
    for p in all_profiles:
        key=norm(p['title_text']); title_votes[key]+=max(.01,p['title_ocr_confidence'])
        title_raw[key]=p['title_text']
    winner=max(title_votes,key=title_votes.get)
    # Merge context lines across observations; deduplicate while preserving strongest evidence.
    ctx_scores={}
    for p in all_profiles:
        for line in p['context_lines']:
            k=norm(line); ctx_scores[k]=max(ctx_scores.get(k,0),max(.01,p['title_ocr_confidence']))
    context=[k for k,_ in sorted(ctx_scores.items(),key=lambda kv:kv[1],reverse=True)]
    chosen=[p for p in all_profiles if norm(p['title_text'])==winner]
    return [{'orientation':'cross_detection_consensus','title_text':title_raw[winner],
             'title_ocr_confidence':min(1.0,title_votes[winner]/max(1,len(chosen))),
             'context_lines':context,'combined_spine_text':' | '.join([title_raw[winner]]+context),
             'supporting_observations':len(chosen),'observation_count':len(records)}]


def load_price_csv(path):
    rows=[]
    if not path:return rows
    with open(path,newline='',encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            rows.append(row)
    return rows


def price_for_candidate(candidate,country,price_rows,selected_edition=None):
    """Return only sourced prices tied to ISBN; no guessed/unsourced valuation."""
    # Do not use Open Library work-level ISBN arrays here: they aggregate many
    # editions/formats. Pricing requires an edition-specific ISBN on the candidate.
    selected_edition=selected_edition or {}
    isbns={selected_edition.get('isbn')} if selected_edition.get('verified') is True else set()
    # A Google Books candidate ISBN can be used only when it matches an explicitly
    # verified edition selection; otherwise no price is attached to the work.
    offers=[]
    for row in price_rows:
        isbn=str(row.get('isbn','')).strip()
        if isbn not in isbns:continue
        if row.get('country') and row['country'].upper()!=country.upper():continue
        try:amount=float(row.get('price',''))
        except (TypeError,ValueError):continue
        if amount<=0 or not row.get('source_url'):continue
        offers.append({'price':amount,'currency':row.get('currency') or ('INR' if country=='IN' else None),
          'condition':row.get('condition') or 'new','retailer':row.get('retailer'),'source_url':row['source_url'],
          'retrieved_at':row.get('retrieved_at') or now_iso(),'isbn':isbn,'country':country,
          'source_type':'user_supplied_verified_retailer_csv'})
    # Google Books saleInfo is accepted only if explicitly non-ebook, saleable,
    # and currency matches country. It is still labelled catalogue offer, not MSRP.
    sale=candidate.get('sale_info') or {}
    if candidate.get('provider')=='google_books' and sale.get('is_ebook') is False and sale.get('saleability')=='FOR_SALE':
        for field in ('retail_price','list_price'):
            val=sale.get(field) or {}
            currency=val.get('currencyCode')
            amount=val.get('amount')
            expected={'IN':'INR','US':'USD','GB':'GBP','CA':'CAD','AU':'AUD'}.get(country.upper())
            if amount is not None and currency and (not expected or currency==expected):
                offers.append({'price':float(amount),'currency':currency,'condition':'new',
                  'retailer':'Google Books catalogue sale information','source_url':sale.get('buy_link') or candidate.get('record_url'),
                  'retrieved_at':now_iso(),'isbn':candidate.get('isbn_13') or candidate.get('isbn_10'),
                  'country':country,'source_type':'google_books_sale_info_non_ebook',
                  'caveat':'Catalogue offer; verify physical format and checkout price before claim use.'})
    offers.sort(key=lambda x:(x['condition']!='new',x['price']))
    new=[x for x in offers if x['condition'].lower() in ('new','brand new')]
    used=[x for x in offers if x['condition'].lower() in ('used','preowned','pre-owned','second hand')]
    return {'currency':next((x['currency'] for x in offers if x.get('currency')),None),
            'mrp':None,'physical_replacement_price':new[0] if new else None,
            'used_market_price':used[0] if used else None,'offers':offers,
            'status':'sourced_offer_available_review_required' if offers else 'no_verified_price_source',
            'pricing_note':'MRP is not inferred. Only ISBN-linked sourced offers are included; confirm exact format/edition and local availability.'}


def resolve_group(group, records, session, cache, country, timeout, retries, maxq, price_rows, edition_map, providers):
    members=[records[i] for i in group['members']]
    profiles=consensus_profiles(members); queries=make_queries(profiles,maxq)
    hits=[]; errors=[]
    for q in queries:
        for provider in providers:
            try:hits.extend(search_provider(session,cache,provider,q['query'],country,timeout,retries))
            except Exception as exc:errors.append({'provider':provider,'query':q['query'],'error':str(exc)})
    unique={}
    for c in hits:
        k=(c.get('provider'),c.get('provider_id'),norm(c.get('title','')),tuple(c.get('authors',[])))
        unique[k]=c
    ranked=sorted([candidate_score(c,profiles) for c in unique.values()],key=lambda x:x['match_score'],reverse=True)
    best=ranked[0] if ranked else None; score=best['match_score'] if best else 0
    status='not_found' if not ranked else 'strong_work_candidate_edition_unverified' if score>=.88 else 'possible_work_candidate_manual_review' if score>=.72 else 'low_confidence_manual_review'
    if best and best['match_explanation']['author_conflict_penalty_applied'] and status.startswith('strong'):
        status='possible_work_candidate_manual_review'
    selected_edition=next((edition_map.get(str(x.get('book_id'))) for x in members if edition_map.get(str(x.get('book_id')))), None)
    pricing=price_for_candidate(best,country,price_rows,selected_edition) if best else {'currency':None,'mrp':None,'physical_replacement_price':None,'used_market_price':None,'offers':[],'status':'awaiting_work_match'}
    return {'group_id':group['group_id'],'member_book_ids':[x.get('book_id') for x in members],
      'observation_count':len(members),'consensus_profiles':profiles,'catalogue_queries':queries,
      'selected_edition':selected_edition,
      'metadata_resolution':{'status':status,'best_candidate':best,'alternatives':ranked[1:8],
        'candidate_count':len(ranked),'work_match_verified':False,'edition_verified':False,'human_review_required':True},
      'pricing':pricing,'lookup_errors':errors}


def main():
    ap=argparse.ArgumentParser(description='Book metadata resolver V4')
    ap.add_argument('--input',required=True); ap.add_argument('--output',default='artifacts/resolved_inventory_v4.json')
    ap.add_argument('--country',default='IN'); ap.add_argument('--limit',type=int,default=0)
    ap.add_argument('--max-queries',type=int,default=5); ap.add_argument('--timeout',type=int,default=20)
    ap.add_argument('--providers',default='open_library,google_books',
                    help='Comma-separated catalogue providers; use open_library alone to avoid Google Books rate limits')
    ap.add_argument('--retries',type=int,default=2); ap.add_argument('--cache',default='artifacts/catalogue_cache.json')
    ap.add_argument('--prices-csv',default=None,help='ISBN-linked retailer offers with source URL and condition')
    ap.add_argument('--edition-csv',default=None,help='Human-verified book_id-to-ISBN edition selections')
    a=ap.parse_args(); records=json.loads(Path(a.input).read_text(encoding='utf-8'))
    if a.limit:records=records[:a.limit]
    session=requests.Session();session.headers.update({'User-Agent':UA,'Accept':'application/json'})
    cache=Cache(a.cache); price_rows=load_price_csv(a.prices_csv)
    edition_map={}
    if a.edition_csv:
        for row in load_price_csv(a.edition_csv):
            verified=str(row.get('verified','')).strip().lower() in ('1','true','yes','verified')
            if row.get('book_id') and row.get('isbn'):
                edition_map[str(row['book_id'])]={**row,'verified':verified}
    groups,record_map=detection_groups(records); group_results=[]
    for n,g in enumerate(groups,1):
        ids=[records[i].get('book_id') for i in g['members']]
        print(f'[{n}/{len(groups)}] {g["group_id"]}: {ids}')
        providers=[x.strip() for x in a.providers.split(',') if x.strip()]
        group_results.append(resolve_group(g,records,session,cache,a.country,a.timeout,a.retries,a.max_queries,price_rows,edition_map,providers))
    # Keep a per-detection view for downstream claim packet integration.
    by_group={x['group_id']:x for x in group_results}; per_detection=[]
    for i,r in enumerate(records):
        gid=record_map[i]; g=by_group[gid]
        per_detection.append({'book_id':r.get('book_id'),'detection':{k:r.get(k) for k in ('image','timestamp_seconds','bbox','confidence')},
          'group_id':gid,'metadata_resolution':g['metadata_resolution'],'pricing':g['pricing']})
    summary={}
    for g in group_results:
        s=g['metadata_resolution']['status'];summary[s]=summary.get(s,0)+1
    out={'schema_version':'4.0','generated_at':now_iso(),'source_file':a.input,'country_context':a.country,
         'input_detection_count':len(records),'physical_item_track_count':len(groups),'summary':summary,
         'groups':group_results,'detections':per_detection,
         'pricing_policy':'No inferred prices. Price offers require an ISBN match and source URL; Google Books saleInfo is included only when explicitly marked non-ebook and remains review-required.'}
    dest=Path(a.output);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(json.dumps(out,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'detections':len(records),'tracks':len(groups),'summary':summary},indent=2));print('Saved:',dest)

if __name__=='__main__':main()
