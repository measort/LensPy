from dataclasses import dataclass
from unittest.mock import patch as spy
import asyncio, sys
import lenspy as lp
from lenspy.results import Segment
assert lp.__version__ == sys.argv[1], lp.__file__
many = lp.each_list(int)
group = (lp.ValidationFailure("one"), lp.ValidationFailure("two"))
def validate(n):
    return lp.Invalid(group) if n < 0 else lp.Valid(n + 1)
async def validate_async(n): return validate(n)
def rejected_pair(a,b):
    raise lp.ValidationRejected(lp.ValidationFailure("pair"))
def left(app,effect,source):
    a,b,c = [effect(x) for x in source]
    return app.lift2(lambda ab,c:(*ab,c), app.lift2(rejected_pair,a,b),c)
def right(app,effect,source):
    a,b,c = [effect(x) for x in source]
    return app.lift2(lambda a,bc:rejected_pair(a,bc[0]),a,app.lift2(lambda b,c:(b,c),b,c))
@dataclass(frozen=True)
class Window:
    lower:int
    upper:int
    def __post_init__(self):
        if self.upper-self.lower != 10:
            raise lp.ValidationRejected(lp.ValidationFailure("width"))
lower=lp.field(lp.dataclass_field(Window,"lower",int))
upper=lp.field(lp.dataclass_field(Window,"upper",int))
async def bump(n):
    await asyncio.sleep(0)
    return n+10
async def main():
    for label,source in [("clean",list(range(1000))),("mixed",[-1 if n%16==0 else n for n in range(1000)])]:
        for mode,run in [("sync", many.modify_validated(validate)), ("async", many.modify_validated_async(validate_async))]:
            with spy("lenspy._checked.Segment",wraps=Segment) as ctor:
                out=await run(source) if mode=="async" else run(source)
                print(lp.__version__, label, mode, "runtime Segment calls",ctor.call_count,
                      "issues",len(out.errors) if isinstance(out,lp.Invalid) else 0)
    for walk in [left,right]:
        optic=lp.custom_traversal(lambda p,body:p.wander(walk,body),name="group")
        s=optic.modify_validated(validate)((1,2,-1))
        a=await optic.modify_validated_async(validate_async)((1,2,-1))
        assert a==s
        print(lp.__version__,"rejecting rebuild",walk.__name__,s)
    src=Window(1,11)
    try:
        await lower.modify_async(bump).then_async(upper.modify_async(bump))(src)
    except lp.ValidationRejected as e:
        print(lp.__version__,"sequential async intermediate invariant fails",e)
    else:
        raise AssertionError("expected the intermediate candidate to fail")
    assert lp.patch(lp.edit_with(lower,lambda x:x+10),lp.edit_with(upper,lambda x:x+10))(src)==lp.Valid(Window(11,21))
    print(lp.__version__,"sync grouped patch succeeds")
asyncio.run(main())
