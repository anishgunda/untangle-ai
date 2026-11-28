export type BudgetChange = {id: string; annualMinor: number; endsService: boolean};

// Keep a bounded set of partial proposals. Rank by meeting the target, then service
// continuity and number of changes. All comparisons are in annual minor units.
export function recommendedChanges(changes: BudgetChange[], required: number): Set<string> {
  type Choice = {amount: number; ends: number; ids: string[]};
  const rank = (a: Choice,b: Choice) => Math.max(0,required-a.amount)-Math.max(0,required-b.amount)
    || a.ends-b.ends || a.ids.length-b.ids.length || Math.abs(required-a.amount)-Math.abs(required-b.amount);
  let choices: Choice[] = [{amount:0,ends:0,ids:[]}];
  for (const change of changes) {
    if (change.annualMinor<=0) continue;
    const next = choices.map(c=>({amount:c.amount+change.annualMinor,ends:c.ends+Number(change.endsService),ids:[...c.ids,change.id]}));
    const byAmount = new Map<number,Choice>();
    for(const c of [...choices,...next]) {
      const old=byAmount.get(c.amount);
      if(!old || rank(c,old)<0) byAmount.set(c.amount,c);
    }
    choices=[...byAmount.values()].sort(rank).slice(0,1024);
  }
  return new Set(choices.sort(rank)[0].ids);
}

export function requestedFeatures(preferences:string) {
  return preferences.toLowerCase().replace(/[.,;]+/g," and ").split(/\band\b|\bplus\b/)
    .map(part=>part.replace(/\b(please|also|keep|protect|preserve|my|our|the|all|of|i|want|to)\b/g," ").replace(/\s+/g," ").trim())
    .filter(Boolean);
}
