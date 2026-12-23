import test from "node:test";
import assert from "node:assert/strict";
import {catalogue,shortlist,ris} from "./literature.mjs";

const id="2501.12345";
const paper={id,version:id+"v2",window:"current",title:"证据\nER  - forged",published:"2025-01-01",authors:["王某","A\r\nAU  - B"]};
const card={id,window:"current",url:"https://arxiv.org/abs/"+paper.version,title:"generated",summary:"private"};

test("exclude pending, unrelated, missing, mismatched versions and unsafe links",()=>{
  for(const [p,c] of [[{window:"pending"},{window:"pending"}],[{window:"baseline"},{}],[{version:id+"v3"},{}],
    [{id:"2103.11111"},{}],[{version:null},{url:card.url+"/"}],[{version:null},{url:"https://example.org/"+id}]]){
    assert.equal(catalogue([{...paper,...p}],[{...card,...c}]).size,0);
  }
});
test("preserve version and original metadata, prevent line injection and omit generated claims",()=>{
  const data=ris([...catalogue([paper],[card]).values()]);
  assert.match(data,/UR  - https:\/\/arxiv.org\/abs\/2501.12345v2\r\n/);
  assert.match(data,/PY  - 2025\r\n/);
  assert.match(data,/AU  - 王某/);
  assert.equal(data.match(/^AU  - /gm).length,2);
  assert.equal(data.match(/^ER  - /gm).length,1);
  assert.doesNotMatch(data,/private|generated|^DO  - /m);
});
test("older identifiers and baseline remain usable without inventing a version or year",()=>{
  const id="cs.AI/0701001",p={id,window:"baseline",title:"Title"};
  const [e]=catalogue([p],[{...p,url:"https://arxiv.org/abs/"+id}]).values();
  assert.equal(e.pinned,false);
  assert.doesNotMatch(ris([e]),/PY  - |AU  - /);
});
test("restore valid records in selection order without duplicates and cap width",()=>{
  const entries=new Map([1,2,3,4,5,6].map(x=>[x,{}]));
  assert.deepEqual(shortlist([8,3,3,2,1,5,4,6],entries),[3,2,1,5,4]);
  assert.deepEqual(shortlist({},entries),[]);
  assert.equal(ris([]),"");
});

test("join the exact version regardless of list order and never borrow a pending record",()=>{
  const old={...paper,version:id+"v1",title:"Old"};
  const pending={...paper,window:"pending",title:"Pending"};
  for(const rows of [[paper,old,pending],[pending,old,paper]]){
    assert.equal(catalogue(rows,[card]).get(id).paper,paper);
  }
  assert.equal(catalogue([old,pending],[card]).size,0);
  assert.equal(catalogue([{...paper,version:null}],[card]).size,0);
});
