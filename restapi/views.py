"""Kora API"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.db.models.query import Prefetch
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.serializers import ValidationError

from calculator.models import (
    Crop,
    CropLayout,
    FieldBook,
    Management,
    ManagementType,
    ParameterObservation,
    ParameterTarget,
    TraitObservation,
    TraitTarget,
)
from calculator.serializers import CropImportRequestSerializer
from calculator.targets import delete_target
from collect.models import Cart, CartItem, Germinability, Sample, SampleWeight, Storage, StoragePosition
from collect.serializers import GerminabilitySerializer, SampleWeightSerializer
from describe.models import (
    Description,
    Expression,
    Protocol,
    State,
    Trait,
    Workspace,
    WorkspaceElement,
)
from describe.serializers import DescriptionImportRequestSerializer
from parameters.models import Parameter, VarietalParameter
from register.models import Entity, PlantSpecies, PlantVariety, PlantVarietyName, Protection, ProtectionType
from register.serializers import (
    EntityImportRequestSerializer,
    PlantVarietyImportRequestSerializer,
    ProtectionImportRequestSerializer,
)
from restapi.decorators import document_bulk_create, document_idempotent_target_create
from restapi.permissions import KoraModelPermissions
from restapi.serializers.generic import SpreadsheetImportResponseSerializer
from restapi.serializers.models import (
    CartItemSerializer,
    CartSerializer,
    CropLayoutSerializer,
    CropSerializer,
    DescriptionSerializer,
    EntitySerializer,
    ExpressionSerializer,
    FieldBookSerializer,
    ManagementSerializer,
    ManagementTypeSerializer,
    ParameterObservationSerializer,
    ParameterSerializer,
    ParameterTargetSerializer,
    PlantSpeciesSerializer,
    PlantVarietySerializer,
    ProtectionSerializer,
    ProtectionTypeSerializer,
    ProtocolSerializer,
    SampleSerializer,
    StateSerializer,
    StoragePositionSerializer,
    StorageSerializer,
    TraitObservationSerializer,
    TraitSerializer,
    TraitTargetSerializer,
    VarietalParameterSerializer,
    WorkspaceElementSerializer,
    WorkspaceSerializer,
)
from restapi.viewsets import BulkCreateActionMixin, JSONLExportMixin, KoraViewSet, SpreadsheetImportActionMixin

from .filters import (
    CropFilter,
    CropLayoutFilter,
    DescriptionFilter,
    EntityFilter,
    ExpressionFilter,
    FieldBookFilter,
    GerminabilityFilter,
    ManagementFilter,
    ParameterFilter,
    ParameterObservationFilter,
    ParameterTargetFilter,
    PlantSpeciesFilter,
    PlantVarietyFilter,
    ProtectionFilter,
    ProtocolFilter,
    SampleFilter,
    SampleWeightFilter,
    StateFilter,
    StorageFilter,
    StoragePositionFilter,
    TraitFilter,
    TraitObservationFilter,
    TraitTargetFilter,
    VarietalParameterFilter,
)


@document_bulk_create(PlantSpeciesSerializer, name="plant species")
class PlantSpeciesViewSet(KoraViewSet):
    queryset = PlantSpecies.objects.all()
    serializer_class = PlantSpeciesSerializer
    filterset_class = PlantSpeciesFilter


@document_bulk_create(PlantVarietySerializer, name="plant varieties")
class PlantVarietyViewSet(SpreadsheetImportActionMixin, KoraViewSet):
    queryset = PlantVariety.objects.all().select_related("species").prefetch_related("names").order_by("created_at")
    serializer_class = PlantVarietySerializer
    filterset_class = PlantVarietyFilter

    def perform_spreadsheet_import_create(self, objs):
        with transaction.atomic():
            created = PlantVariety.objects.bulk_create(
                [obj for obj in objs if obj],
                batch_size=1000,
            )
            PlantVarietyName.objects.bulk_create(
                [PlantVarietyName(name=obj.name, variety=obj) for obj in created],
                batch_size=1000,
            )
        return len(created)

    @extend_schema(responses=SpreadsheetImportResponseSerializer)
    @action(detail=False, methods=["post"], serializer_class=PlantVarietyImportRequestSerializer)
    def spreadsheet_import(self, request):
        """Import varieties from a spreadsheet file.

        Supported file formats are CSV, XLS, XLSX, and ODS. The first
        row must contain the column names described below.

        Select ``Validate only`` to check the file for errors without
        importing any rows.

        **Accepted columns**:

        - ``name`` (text, required): denomination of the variety;
        - ``species_id`` (integer, required): ID of the species (see
          :http:get:`/api/species/`).

        A row is skipped if a variety with the same ``name`` and
        ``species_id`` already exists. Existing varieties are not updated.
        To create another variety with the same name, use the user interface.
        """
        return super().spreadsheet_import(request)


@document_bulk_create(EntitySerializer, name="entities")
class EntityViewSet(SpreadsheetImportActionMixin, KoraViewSet):
    queryset = Entity.objects.all()
    serializer_class = EntitySerializer
    filterset_class = EntityFilter

    def perform_spreadsheet_import_create(self, objs):
        created = Entity.objects.bulk_create([obj for obj in objs if obj], batch_size=1000)
        return len(created)

    @extend_schema(responses=SpreadsheetImportResponseSerializer)
    @action(detail=False, methods=["post"], serializer_class=EntityImportRequestSerializer)
    def spreadsheet_import(self, request):
        """Import entities from a spreadsheet file.

        Supported file formats are CSV, XLS, XLSX, and ODS. The first
        row must contain the column names described below.

        Select ``Validate only`` to check the file for errors without
        importing any rows.

        **Accepted columns**:

        - ``name`` (text, required): entity name;
        - ``type`` (text, optional): entity type. Accepted values are ``IN``
          (Individual), ``PA`` (Partnership), ``CO`` (Company), and ``CP``
          (Cooperative);
        - ``country`` (text, optional): ISO 3166-1 alpha-2 country code;
        - ``contact`` (text, optional): contact information;
        - ``email`` (text, optional): email address.

        A row is skipped if an entity with the same ``name`` already exists.
        Existing entities are not updated. Semicolons in ``name`` are treated
        as part of a single entity name.
        """
        return super().spreadsheet_import(request)


class ProtectionTypeViewSet(viewsets.ModelViewSet):
    permission_classes = [KoraModelPermissions]
    serializer_class = ProtectionTypeSerializer
    queryset = ProtectionType.objects.all()


@document_bulk_create(ProtectionSerializer, name="protections")
class ProtectionViewSet(SpreadsheetImportActionMixin, KoraViewSet):
    serializer_class = ProtectionSerializer
    filterset_class = ProtectionFilter

    def get_queryset(self):
        entity_qs = Entity.objects.all().order_by("name")
        return Protection.objects.select_related("type", "variety__species").prefetch_related(
            Prefetch("applicants", queryset=entity_qs), Prefetch("maintainers", queryset=entity_qs)
        )

    def perform_spreadsheet_import_create(self, objs):
        valid_objs = [(obj, apps, mains) for obj, apps, mains in objs if obj]

        with transaction.atomic():
            protections = [obj for obj, _, _ in valid_objs]
            Protection.objects.bulk_create(protections, batch_size=1000)

            apps_through = Protection.applicants.through
            mains_through = Protection.maintainers.through

            apps_rels = [
                apps_through(protection_id=protection.id, entity_id=entity_id)
                for protection, applicants, _ in valid_objs
                for entity_id in {entity.pk for entity in applicants}
            ]
            mains_rels = [
                mains_through(protection_id=protection.id, entity_id=entity_id)
                for protection, _, maintainers in valid_objs
                for entity_id in {entity.pk for entity in maintainers}
            ]

            apps_through.objects.bulk_create(apps_rels, batch_size=1000)
            mains_through.objects.bulk_create(mains_rels, batch_size=1000)

        return len(protections)

    @extend_schema(responses=SpreadsheetImportResponseSerializer)
    @action(detail=False, methods=["post"], serializer_class=ProtectionImportRequestSerializer)
    def spreadsheet_import(self, request):
        """Import protections from a spreadsheet file.

        Supported file formats are CSV, XLS, XLSX, and ODS. The first
        row must contain the column names described below.

        Select ``Validate only`` to check the file for errors without
        importing any rows.

        **Accepted columns**:

        - ``name`` (text, required): variety name. The variety is matched
        against existing varieties using both ``name`` and ``species_id``.
        Validation fails if no matching variety is found;
        - ``species_id`` (integer, required): ID of the variety's species
        (see :http:get:`/api/species/`);
        - ``type`` (text, required): three-letter protection type code
        (see :http:get:`/api/protection_types/`);
        - ``reference`` (text, optional): reference number or code, such as
        an application number;
        - ``status`` (text, optional): protection status. Accepted values are
        ``G`` (Granted), ``T`` (Terminated), ``A`` (Active Application),
        ``W`` (Withdrawn), ``R`` (Refused), and ``S`` (Surrendered);
        - ``country`` (text, optional): ISO 3166-1 alpha-2 country code;
        - ``date_start`` (date, optional): protection start date in
        ``YYYY-MM-DD`` format;
        - ``date_end`` (date, optional): protection end date in
        ``YYYY-MM-DD`` format;
        - ``applicants`` (text, optional): semicolon-separated applicant
        names;
        - ``maintainers`` (text, optional): semicolon-separated maintainer
        names;
        - ``note`` (text, optional): additional information.

        The ``applicants`` and ``maintainers`` columns may contain multiple
        entity names separated by semicolons, for example
        ``Entity A; Entity B``. Do not use semicolon-separated names when
        importing entities: they will be interpreted as one entity name.

        Rows whose combination of ``type``, ``name``, ``species_id``, and
        ``country`` already exists are skipped and are not updated.

        """
        return super().spreadsheet_import(request)


@document_bulk_create(ProtocolSerializer, name="protocols")
class ProtocolViewSet(KoraViewSet):
    queryset = Protocol.objects.select_related("plantspecies").all()
    serializer_class = ProtocolSerializer
    filterset_class = ProtocolFilter


@document_bulk_create(TraitSerializer, name="traits")
class TraitViewSet(KoraViewSet):
    queryset = Trait.objects.all()
    serializer_class = TraitSerializer
    filterset_class = TraitFilter


@document_bulk_create(StateSerializer, name="states")
class StateViewSet(KoraViewSet):
    queryset = State.objects.select_related("trait").all()
    serializer_class = StateSerializer
    filterset_class = StateFilter


@document_bulk_create(DescriptionSerializer, name="descriptions")
class DescriptionViewSet(SpreadsheetImportActionMixin, KoraViewSet):
    serializer_class = DescriptionSerializer
    queryset = Description.objects.select_related("variety__species", "protocol", "label").all()
    filterset_class = DescriptionFilter

    def perform_spreadsheet_import_create(self, objs):
        with transaction.atomic():
            descriptions = [description for description, _ in objs]
            Description.objects.bulk_create(descriptions, batch_size=1000)
            Expression.objects.bulk_create(
                [
                    Expression(description=description, state=state, note="")
                    for description, states in objs
                    for state in states
                ],
                batch_size=1000,
            )
        return len(descriptions)

    @extend_schema(responses=SpreadsheetImportResponseSerializer)
    @action(detail=False, methods=["post"], serializer_class=DescriptionImportRequestSerializer)
    def spreadsheet_import(self, request):
        """Import variety descriptions from a spreadsheet file.

        Supported file formats are CSV, XLS, XLSX, and ODS. The first
        row must contain the column names described below.

        Select ``Validate only`` to check the file for errors without
        importing any rows.

        **Accepted columns**:

        - ``variety_name`` (text, required): name of the variety. It is
          matched against existing varieties with the species of the
          selected protocol; validation fails if no variety or more than
          one variety matches;
        - ``label_name`` (text, optional): name of an existing
          description label. Validation fails if the label does not
          exist; leave the cell blank for no label;
        - ``notes`` (text, optional): free text notes (max 500
          characters);
        - any other column whose header is a trait numeric id (integer):
          each cell must hold the numeric id of a state of that trait,
          and creates an expression for the description. Blank cells are
          ignored. Columns with non-numeric headers are ignored.

        A row whose combination of ``variety_name``, ``label_name``, and
        protocol already exists is skipped and is not updated. Rows with
        the same ``variety_name`` and ``label_name`` within one file are
        reported as errors and the whole import fails.
        """
        return super().spreadsheet_import(request)


@document_bulk_create(ExpressionSerializer, name="expressions")
class ExpressionViewSet(KoraViewSet):
    serializer_class = ExpressionSerializer
    queryset = Expression.objects.select_related("description", "state__trait").all()
    filterset_class = ExpressionFilter


class FieldBookViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [KoraModelPermissions]
    serializer_class = FieldBookSerializer
    queryset = FieldBook.objects.select_related("layout__location").mutable().order_by("pk")
    filterset_class = FieldBookFilter

    def perform_destroy(self, instance):
        if not instance.is_deletable:
            raise ValidationError({"detail": instance.cant_delete_msg})
        super().perform_destroy(instance)


class ObservationViewSet(
    BulkCreateActionMixin,
    JSONLExportMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [KoraModelPermissions]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "destroy":
            return queryset.mutable()
        return queryset

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @transaction.atomic
    def perform_bulk_create(self, serializer):
        serializer.save(created_by=self.request.user)


@document_bulk_create(TraitObservationSerializer, name="trait observations")
class TraitObservationViewSet(ObservationViewSet):
    serializer_class = TraitObservationSerializer
    filterset_class = TraitObservationFilter
    queryset = TraitObservation.objects.select_related(
        "crop__layout__location",
        "crop__variety__species",
        "step__fieldbook",
        "state__trait__protocol",
        "created_by",
    )


@document_bulk_create(ParameterObservationSerializer, name="parameter observations")
class ParameterObservationViewSet(ObservationViewSet):
    serializer_class = ParameterObservationSerializer
    filterset_class = ParameterObservationFilter
    queryset = ParameterObservation.objects.select_related(
        "crop__layout__location",
        "crop__variety__species",
        "step__fieldbook",
        "parameter",
        "created_by",
    )


@document_bulk_create(ParameterSerializer, name="parameters")
class ParameterViewSet(KoraViewSet):
    queryset = Parameter.objects.all()
    serializer_class = ParameterSerializer
    filterset_class = ParameterFilter


@document_bulk_create(VarietalParameterSerializer, name="varietalparameters")
class VarietalParameterViewSet(KoraViewSet):
    queryset = VarietalParameter.objects.select_related("parameter").all()
    serializer_class = VarietalParameterSerializer
    filterset_class = VarietalParameterFilter


class TargetViewSet(
    JSONLExportMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [KoraModelPermissions]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        response_status = status.HTTP_201_CREATED if serializer.created_count else status.HTTP_200_OK
        return Response(serializer.data, status=response_status, headers=self.get_success_headers(serializer.data))

    @action(
        detail=False,
        methods=["post"],
        url_path="bulk",
        filter_backends=[],
        pagination_class=None,
        name="Bulk create",
    )
    def bulk(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, many=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        response_status = status.HTTP_201_CREATED if serializer.created_count else status.HTTP_200_OK
        return Response(serializer.data, status=response_status)

    def destroy(self, request, *args, **kwargs):
        target = self.get_object()
        try:
            delete_target(target)
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


@document_idempotent_target_create(TraitTargetSerializer)
class TraitTargetViewSet(TargetViewSet):
    serializer_class = TraitTargetSerializer
    filterset_class = TraitTargetFilter
    queryset = TraitTarget.objects.select_related(
        "step__crop__variety__species",
        "step__fieldbook__layout",
        "trait__protocol",
    )


@document_idempotent_target_create(ParameterTargetSerializer)
class ParameterTargetViewSet(TargetViewSet):
    serializer_class = ParameterTargetSerializer
    filterset_class = ParameterTargetFilter
    queryset = ParameterTarget.objects.select_related(
        "step__crop__variety__species",
        "step__fieldbook__layout",
        "parameter",
    )


class StorageReorderSerializer(serializers.Serializer):
    order = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False)


@document_bulk_create(StorageSerializer, name="storages")
class StorageViewSet(KoraViewSet):
    queryset = Storage.objects.all()
    serializer_class = StorageSerializer
    filterset_class = StorageFilter

    @extend_schema(request=StorageReorderSerializer, responses={204: None})
    @action(detail=False, methods=["post"], url_path="reorder", permission_classes=[IsAuthenticated])
    def reorder(self, request):
        if not request.user.has_perm("collect.change_storage"):
            raise PermissionDenied()
        serializer = StorageReorderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            Storage.objects.reorder(serializer.validated_data["order"], complete=True)
        except ValueError as exc:
            raise ValidationError({"order": str(exc)}) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_destroy(self, instance):
        with transaction.atomic():
            Storage.objects.lock_priority()
            instance.delete()


@document_bulk_create(StoragePositionSerializer, name="storagepositions")
class StoragePositionViewSet(KoraViewSet):
    queryset = StoragePosition.objects.select_related("storage")
    serializer_class = StoragePositionSerializer
    filterset_class = StoragePositionFilter


@document_bulk_create(SampleSerializer, name="samples")
class SampleViewSet(KoraViewSet):
    queryset = Sample.objects.with_availability().with_germination()
    serializer_class = SampleSerializer
    filterset_class = SampleFilter


@document_bulk_create(SampleWeightSerializer, name="sampleweights")
class SampleWeightViewSet(KoraViewSet):
    queryset = SampleWeight.objects.select_related("sample").all()
    serializer_class = SampleWeightSerializer
    filterset_class = SampleWeightFilter


@document_bulk_create(GerminabilitySerializer, name="germinabilities")
class GerminabilityViewSet(KoraViewSet):
    queryset = Germinability.objects.select_related("sample").all()
    serializer_class = GerminabilitySerializer
    filterset_class = GerminabilityFilter


class CartItemViewSet(KoraViewSet):
    serializer_class = CartItemSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return CartItem.objects.none()

        user = self.request.user
        cart = self.kwargs["cart"]
        return CartItem.objects.select_related(
            "sample__variety__species",
            "sample__position__storage",
        ).filter(cart__user=user, cart__pk=cart)

    def get_cart(self):
        return get_object_or_404(Cart.objects.filter(user=self.request.user), pk=self.kwargs["cart"])

    def perform_create(self, serializer):
        serializer.save(cart=self.get_cart())

    def perform_bulk_create(self, serializer):
        serializer.save(cart=self.get_cart())


class CropLayoutViewSet(viewsets.ModelViewSet):
    permission_classes = [KoraModelPermissions]
    serializer_class = CropLayoutSerializer
    queryset = CropLayout.objects.select_related("location").all()
    filterset_class = CropLayoutFilter

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action in {"update", "partial_update"}:
            return queryset.visible()
        return queryset

    def destroy(self, request, *args, **kwargs):
        layout = self.get_object()
        try:
            self.perform_destroy(layout)
        except ProtectedError:
            return Response({"detail": layout.cant_delete_msg}, status=status.HTTP_409_CONFLICT)

        return Response(status=status.HTTP_204_NO_CONTENT)


class ManagementViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [KoraModelPermissions]
    serializer_class = ManagementSerializer
    queryset = Management.objects.order_by("date", "pk")
    filterset_class = ManagementFilter


class ManagementTypeViewSet(viewsets.ModelViewSet):
    permission_classes = [KoraModelPermissions]
    serializer_class = ManagementTypeSerializer
    queryset = ManagementType.objects.all()

    def destroy(self, request, *args, **kwargs):
        management_type = self.get_object()
        try:
            self.perform_destroy(management_type)
        except ProtectedError:
            return Response({"detail": management_type.cant_delete_msg}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CartViewSet(viewsets.ModelViewSet):
    permission_classes = [KoraModelPermissions]
    serializer_class = CartSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Cart.objects.none()

        return Cart.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class WorkspaceViewSet(viewsets.ModelViewSet):
    permission_classes = [KoraModelPermissions]
    serializer_class = WorkspaceSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Workspace.objects.none()

        return Workspace.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class WorkspaceElementViewSet(KoraViewSet):
    serializer_class = WorkspaceElementSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return WorkspaceElement.objects.none()

        user = self.request.user
        workspace = self.kwargs["workspace"]
        return (
            WorkspaceElement.objects.select_related(
                "description__variety__species",
                "description__protocol",
                "description__label",
            )
            .prefetch_related("description__expressions__state__trait")
            .filter(workspace__user=user, workspace__pk=workspace)
        )

    def get_workspace(self):
        return get_object_or_404(
            Workspace,
            pk=self.kwargs["workspace"],
            user=self.request.user,
        )

    def perform_create(self, serializer):
        serializer.save(workspace=self.get_workspace())

    def perform_bulk_create(self, serializer):
        serializer.save(workspace=self.get_workspace())


class CropViewSet(SpreadsheetImportActionMixin, KoraViewSet):
    permission_classes = [KoraModelPermissions]
    serializer_class = CropSerializer
    queryset = Crop.objects.select_related("variety__species", "layout__location")
    filterset_class = CropFilter

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action in {"update", "partial_update", "destroy"}:
            return queryset.mutable()
        return queryset

    def perform_spreadsheet_import_create(self, objs):
        created = Crop.objects.bulk_create(objs)
        return len(created)

    @extend_schema(responses=SpreadsheetImportResponseSerializer)
    @action(detail=False, methods=["post"], serializer_class=CropImportRequestSerializer)
    def spreadsheet_import(self, request):
        """Import crops from a spreadsheet file.

        Supported file formats are CSV, XLS, XLSX, and ODS. The first
        row must contain the column names described below.

        Select ``Validate only`` to check the file for errors without
        importing any rows.

        **Accepted columns**:

        - ``variety`` (integer, required): the ID of the variety;
        - ``layout`` (integer, required): the ID of the layout;
        - ``order`` (integer): the index used to determine the
          position of the crop within the layout. Crops are ordered
          from top to bottom across the configured number of columns;
        - ``notes`` (text): notes related to the crop;

        """
        return super().spreadsheet_import(request)
