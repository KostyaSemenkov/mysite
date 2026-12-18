from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from . import services


@login_required
def rewards(request):
    return render(request, 'gamification/rewards.html', {
        'summary': services.summary(request.user),
        'rating': services.weekly_rating(),
    })
