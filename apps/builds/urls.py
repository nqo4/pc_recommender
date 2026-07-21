"""
근거: API명세서.md 2장 엔드포인트 요약

*** 프론트엔드가 요청을 끝 슬래시(/) 유무를 섞어서 보내는 경우가 있어(예: POST
/builds/는 슬래시 포함, GET /games/search는 슬래시 미포함), 슬래시 유무 상관없이
둘 다 매칭되도록 각 경로를 두 번씩 등록한다. ***
"""
from django.urls import path
from . import views

urlpatterns = [
    path("builds", views.BuildCreateView.as_view(), name="build-create"),
    path("builds/", views.BuildCreateView.as_view(), name="build-create-slash"),

    path("builds/<int:build_id>", views.BuildDetailView.as_view(), name="build-detail"),
    path("builds/<int:build_id>/", views.BuildDetailView.as_view(), name="build-detail-slash"),

    path("builds/<int:build_id>/history", views.BuildHistoryView.as_view(), name="build-history"),
    path("builds/<int:build_id>/history/", views.BuildHistoryView.as_view(), name="build-history-slash"),

    path("builds/<int:build_id>/branch-a/add-budget", views.BranchAAddBudgetView.as_view(), name="branch-a-add-budget"),
    path("builds/<int:build_id>/branch-a/add-budget/", views.BranchAAddBudgetView.as_view(), name="branch-a-add-budget-slash"),

    path("builds/<int:build_id>/branch-a/negotiate", views.BranchANegotiateView.as_view(), name="branch-a-negotiate"),
    path("builds/<int:build_id>/branch-a/negotiate/", views.BranchANegotiateView.as_view(), name="branch-a-negotiate-slash"),

    path("builds/<int:build_id>/branch-b/frame", views.BranchBFrameView.as_view(), name="branch-b-frame"),
    path("builds/<int:build_id>/branch-b/frame/", views.BranchBFrameView.as_view(), name="branch-b-frame-slash"),

    path("builds/<int:build_id>/branch-b/capacity", views.BranchBCapacityView.as_view(), name="branch-b-capacity"),
    path("builds/<int:build_id>/branch-b/capacity/", views.BranchBCapacityView.as_view(), name="branch-b-capacity-slash"),

    path("builds/<int:build_id>/branch-b/add-game", views.BranchBAddGameView.as_view(), name="branch-b-add-game"),
    path("builds/<int:build_id>/branch-b/add-game/", views.BranchBAddGameView.as_view(), name="branch-b-add-game-slash"),

    path("builds/<int:build_id>/revert", views.BuildRevertView.as_view(), name="build-revert"),
    path("builds/<int:build_id>/revert/", views.BuildRevertView.as_view(), name="build-revert-slash"),

    path("builds/<int:build_id>/finalize", views.BuildFinalizeView.as_view(), name="build-finalize"),
    path("builds/<int:build_id>/finalize/", views.BuildFinalizeView.as_view(), name="build-finalize-slash"),
]
