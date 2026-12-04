from fastapi import APIRouter

from app.schemas import NmckRequest, NmckResponse

router = APIRouter(prefix="/api/nmck", tags=["nmck"])


@router.post("/calculate", response_model=NmckResponse)
async def calculate_nmck(payload: NmckRequest):
    """
    Расчёт НМЦК методом сопоставимых рыночных цен (ст. 22 44-ФЗ, упрощённо):
    среднее арифметическое цен позиций, отфильтрованных от выбросов (>30% от медианы).
    """
    prices = sorted(line.price for line in payload.lines)
    if not prices:
        return NmckResponse(method=payload.method, total=0.0, items_considered=0)

    median = prices[len(prices) // 2]
    filtered = [p for p in prices if median == 0 or abs(p - median) / median <= 0.3]
    if not filtered:
        filtered = prices

    avg_price = sum(filtered) / len(filtered)
    total = sum(avg_price * line.quantity for line in payload.lines)

    return NmckResponse(method=payload.method, total=round(total, 2), items_considered=len(filtered))
